#!/usr/bin/env python
# -*- coding: UTF-8 -*-

# Copyright (c) 2020, Sandflow Consulting LLC
#
# Redistribution and use in source and binary forms, with or without
# modification, are permitted provided that the following conditions are met:
#
# 1. Redistributions of source code must retain the above copyright notice, this
#    list of conditions and the following disclaimer.
# 2. Redistributions in binary form must reproduce the above copyright notice,
#    this list of conditions and the following disclaimer in the documentation
#    and/or other materials provided with the distribution.
#
# THIS SOFTWARE IS PROVIDED BY THE COPYRIGHT HOLDERS AND CONTRIBUTORS "AS IS" AND
# ANY EXPRESS OR IMPLIED WARRANTIES, INCLUDING, BUT NOT LIMITED TO, THE IMPLIED
# WARRANTIES OF MERCHANTABILITY AND FITNESS FOR A PARTICULAR PURPOSE ARE
# DISCLAIMED. IN NO EVENT SHALL THE COPYRIGHT OWNER OR CONTRIBUTORS BE LIABLE FOR
# ANY DIRECT, INDIRECT, INCIDENTAL, SPECIAL, EXEMPLARY, OR CONSEQUENTIAL DAMAGES
# (INCLUDING, BUT NOT LIMITED TO, PROCUREMENT OF SUBSTITUTE GOODS OR SERVICES;
# LOSS OF USE, DATA, OR PROFITS; OR BUSINESS INTERRUPTION) HOWEVER CAUSED AND
# ON ANY THEORY OF LIABILITY, WHETHER IN CONTRACT, STRICT LIABILITY, OR TORT
# (INCLUDING NEGLIGENCE OR OTHERWISE) ARISING IN ANY WAY OUT OF THE USE OF THIS
# SOFTWARE, EVEN IF ADVISED OF THE POSSIBILITY OF SUCH DAMAGE.

"""SCC reader"""

from __future__ import annotations

import logging
import re
from typing import Optional

from ttconv.model import ContentDocument, Body, Div, CellResolutionType, ActiveAreaType
from ttconv.scc.caption_paragraph import SCC_SAFE_AREA_CELL_RESOLUTION_ROWS, \
  SCC_SAFE_AREA_CELL_RESOLUTION_COLUMNS, SCC_ROOT_CELL_RESOLUTION_ROWS, SCC_ROOT_CELL_RESOLUTION_COLUMNS
from ttconv.scc.config import SccReaderConfiguration
from ttconv.scc.context import SccContext
from ttconv.scc.line import SccLine
from ttconv.time_code import FPS_29_97, SmpteTimeCode
from ttconv.style_properties import StyleProperties, LengthType, GenericFontFamilyType

LOGGER = logging.getLogger(__name__)


#
# SCC reader
#

def _parse_start_tc(value: str) -> SmpteTimeCode:
  """Validate the reader option without changing parsing of existing SCC files."""
  if not isinstance(value, str) or not re.fullmatch(r"[0-9]{2}:[0-5][0-9]:[0-5][0-9][:;][0-2][0-9]", value):
    raise ValueError("Expected start_tc in HH:MM:SS:FF or HH:MM:SS;FF format")

  tc = SmpteTimeCode.parse(value, FPS_29_97)
  if tc.is_drop_frame() and tc.get_minutes() % 10 and tc.get_seconds() == 0 and tc.get_frames() < 2:
    raise ValueError("start_tc refers to a skipped drop-frame label")
  return tc


def to_model(scc_content: str, config: Optional[SccReaderConfiguration] = None, progress_callback=lambda _: None):
  """Converts a SCC document to the data model"""

  document = ContentDocument()

  # Safe area must be a 32x15 grid, that represents 80% of the root area
  root_cell_resolution = CellResolutionType(rows=SCC_ROOT_CELL_RESOLUTION_ROWS, columns=SCC_ROOT_CELL_RESOLUTION_COLUMNS)
  document.set_cell_resolution(root_cell_resolution)

  safe_area_x_offset = int((root_cell_resolution.columns - SCC_SAFE_AREA_CELL_RESOLUTION_COLUMNS) / 2)
  safe_area_y_offset = int((root_cell_resolution.rows - SCC_SAFE_AREA_CELL_RESOLUTION_ROWS) / 2)

  context = SccContext(safe_area_x_offset, safe_area_y_offset, config)

  # The active area is equivalent to the safe area
  active_area = ActiveAreaType(
    left_offset=context.safe_area_x_offset / root_cell_resolution.columns,
    top_offset=context.safe_area_y_offset / root_cell_resolution.rows,
    width=(root_cell_resolution.columns - (context.safe_area_x_offset * 2)) / root_cell_resolution.columns,
    height=(root_cell_resolution.rows - (context.safe_area_y_offset * 2)) / root_cell_resolution.rows,
  )
  document.set_active_area(active_area)

  body = Body()
  body.set_doc(document)
  document.set_body(body)

  # the default value of LineHeight ("normal") typically translates to 125% of the font size, which causes regions to overflow.
  body.set_style(StyleProperties.LineHeight, LengthType(value=100, units=LengthType.Units.pct))

  # use a more readable font than the default Courier
  body.set_style(StyleProperties.FontFamily, ("Consolas", "Monaco", GenericFontFamilyType.monospace))

  # add line padding
  body.set_style(StyleProperties.LinePadding, LengthType(value=0.25, units=LengthType.Units.c))

  context.div = Div()
  context.div.set_doc(document)
  body.push_child(context.div)

  start_tc = None
  if config is not None and config.start_tc is not None:
    start_tc = _parse_start_tc(config.start_tc)
    first_hour = None
    previous_hour = start_tc.get_hours()
    previous_frames = None
    day_frames = SmpteTimeCode(24, 0, 0, 0, FPS_29_97, start_tc.is_drop_frame()).to_frames()
    day_offset = 0

  lines = scc_content.splitlines()
  nb_lines = len(lines)

  for (index, line) in enumerate(lines):
    LOGGER.debug(line)
    scc_line = SccLine.from_str(line)

    progress_callback((index + 1) / nb_lines)

    if scc_line is None:
      continue

    if start_tc is not None:
      tc = scc_line.time_code
      if tc.is_drop_frame() != start_tc.is_drop_frame():
        raise ValueError("The drop-frame status of start_tc must match the SCC timecodes")

      # Only unwrap an explicit 23 -> 00 transition. process() advances the
      # line's clock for each word, so save the raw timestamp first.
      if first_hour is None:
        first_hour = tc.get_hours()
      frames = tc.to_frames()
      if previous_hour == 23 and tc.get_hours() == 0:
        day_offset += day_frames
      elif previous_frames is not None and frames < previous_frames:
        raise ValueError("SCC timecodes are out of order")
      previous_hour, previous_frames = tc.get_hours(), frames
      if day_offset:
        tc.add_frames(day_offset)

    scc_line.process(context)

  context.flush()

  if start_tc is not None:
    # Shift display times, not transmission times: a pop-on may load before start_tc.
    offset = start_tc.to_temporal_offset()
    midnight_preload = first_hour == 23 and start_tc.get_hours() == 0
    for index, p in enumerate(context.div):
      # A midnight pop-on may have been preloaded on the preceding day.
      if index == 0 and midnight_preload and p.get_begin() >= day_frames / FPS_29_97:
        offset += day_frames / FPS_29_97
      if p.get_begin() < offset:
        raise ValueError("A caption starts before start_tc")
      p.set_begin(p.get_begin() - offset)
      if p.get_end() is not None:
        p.set_end(p.get_end() - offset)

  return document


def to_disassembly(scc_content: str, show_channels = False) -> str:
  """Dumps an SCC document into the disassembly format"""
  disassembly = ""
  for line in scc_content.splitlines():
    LOGGER.debug(line)
    scc_line = SccLine.from_str(line)

    if scc_line is None:
      continue

    line_to_disassembly = scc_line.to_disassembly(show_channels)
    LOGGER.debug(line_to_disassembly)

    disassembly += line_to_disassembly + "\n"

  return disassembly

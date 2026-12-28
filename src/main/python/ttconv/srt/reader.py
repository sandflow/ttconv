#!/usr/bin/env python
# -*- coding: UTF-8 -*-

# Copyright (c) 2021, Sandflow Consulting LLC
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

"""SRT reader"""

from __future__ import annotations

import typing
import re
import logging
from enum import Enum
from fractions import Fraction
from html.parser import HTMLParser

from ttconv import model
from ttconv import style_properties as styles
from ttconv.utils import parse_color
from ttconv.srt.config import SRTReaderConfiguration

LOGGER = logging.getLogger(__name__)

#
# SRT reader
#

def _none_terminated(iterator):
  for item in iterator:
    yield item
  yield None

# Alignment tag regex for ASS/SSA style tags {\an1} through {\an9}
_ALIGNMENT_TAG_RE = re.compile(r"\{\\an([1-9])\}")

class _SSAAlignment(Enum):
  """ASS/SSA alignment position codes ({\\anN} format).
  
  Numpad layout:
  7=top-left    8=top-center    9=top-right
  4=mid-left    5=mid-center    6=mid-right
  1=bot-left    2=bot-center    3=bot-right
  """
  an1 = (styles.DisplayAlignType.after, styles.TextAlignType.start)
  an2 = (styles.DisplayAlignType.after, styles.TextAlignType.center)
  an3 = (styles.DisplayAlignType.after, styles.TextAlignType.end)
  an4 = (styles.DisplayAlignType.center, styles.TextAlignType.start)
  an5 = (styles.DisplayAlignType.center, styles.TextAlignType.center)
  an6 = (styles.DisplayAlignType.center, styles.TextAlignType.end)
  an7 = (styles.DisplayAlignType.before, styles.TextAlignType.start)
  an8 = (styles.DisplayAlignType.before, styles.TextAlignType.center)
  an9 = (styles.DisplayAlignType.before, styles.TextAlignType.end)

  @classmethod
  def from_code(cls, code: int) -> "_SSAAlignment":
    """Get alignment by numeric code (1-9)."""
    return cls[f"an{code}"]

def _extract_alignment(text: str) -> typing.Tuple[typing.Optional[_SSAAlignment], str]:
  """Extract alignment from text and return (alignment, cleaned_text).
  
  If multiple alignment tags are present, uses the first one and removes all.
  Returns (None, original_text) if no alignment tag found.
  """
  match = _ALIGNMENT_TAG_RE.search(text)
  if match:
    alignment = _SSAAlignment.from_code(int(match.group(1)))
    # Remove all alignment tags from text
    cleaned_text = _ALIGNMENT_TAG_RE.sub("", text)
    return alignment, cleaned_text
  return None, text

def _get_region_for_alignment(
    doc: model.ContentDocument,
    alignment: _SSAAlignment,
    regions_cache: typing.Dict[_SSAAlignment, model.Region]
) -> model.Region:
  """Get or create a region for the given alignment.
  
  Regions are cached to avoid creating duplicates.
  A fixed safe area margin is applied (defined by _DEFAULT_SAFE_AREA_PCT).
  """
  if alignment in regions_cache:
    return regions_cache[alignment]
  
  display_align, text_align = alignment.value
  
  region_id = f"r_{alignment.name}"
  region = model.Region(region_id, doc)
  
  # Apply safe area margin
  region.set_style(
    styles.StyleProperties.Origin,
    styles.CoordinateType(
      x=styles.LengthType(_DEFAULT_SAFE_AREA_PCT, styles.LengthType.Units.pct),
      y=styles.LengthType(_DEFAULT_SAFE_AREA_PCT, styles.LengthType.Units.pct)
    )
  )
  region.set_style(
    styles.StyleProperties.Extent,
    styles.ExtentType(
      height=styles.LengthType(100 - 2 * _DEFAULT_SAFE_AREA_PCT, styles.LengthType.Units.pct),
      width=styles.LengthType(100 - 2 * _DEFAULT_SAFE_AREA_PCT, styles.LengthType.Units.pct)
    )
  )
  region.set_style(styles.StyleProperties.DisplayAlign, display_align)
  region.set_style(styles.StyleProperties.TextAlign, text_align)
  
  # Apply default styling (same as default region)
  region.set_style(styles.StyleProperties.LineHeight, _DEFAULT_LINE_HEIGHT)
  region.set_style(styles.StyleProperties.FontFamily, _DEFAULT_FONT_STACK)
  region.set_style(styles.StyleProperties.FontSize, _DEFAULT_FONT_SIZE)
  region.set_style(styles.StyleProperties.Color, _DEFAULT_TEXT_COLOR)
  region.set_style(
    styles.StyleProperties.TextOutline,
    styles.TextOutlineType(_DEFAULT_OUTLINE_THICKNESS, _DEFAULT_OUTLINE_COLOR)
  )
  
  doc.put_region(region)
  regions_cache[alignment] = region
  
  return region

class _TextParser(HTMLParser):

  def __init__(self, paragraph: model.P, line_number: int) -> None:
    self.line_num: int = line_number
    # each entry is the tag name and whether a span was pushed for it, so
    # that a tag that is ignored still balances its closing tag
    self.tag_stack: typing.List[typing.Tuple[str, bool]] = []
    self.parent: model.ContentElement = paragraph
    super().__init__()

  def handle_starttag(self, tag, attrs):
    tag = tag.lower()

    if tag == "br":
      self.parent.push_child(model.Br(self.parent.get_doc()))
      return

    style_prop = None
    style_value = None

    if tag == "b":
      style_prop = styles.StyleProperties.FontWeight
      style_value = styles.FontWeightType.bold
    elif tag == "i":
      style_prop = styles.StyleProperties.FontStyle
      style_value = styles.FontStyleType.italic
    elif tag == "u":
      style_prop = styles.StyleProperties.TextDecoration
      style_value = styles.TextDecorationType(underline=True)
    elif tag == "font":
      for attr in attrs:
        if attr[0] == "color":
          try:
            style_value = parse_color(attr[1]) if attr[1] else None
          except ValueError:
            style_value = None
          if style_value is None:
            LOGGER.warning("Unknown color %s at line %s", attr[1], self.line_num)
          break
      else:
        LOGGER.warning("Font tag without a color attribute at line %s", self.line_num)

      if style_value is None:
        self.tag_stack.append((tag, False))
        return

      style_prop = styles.StyleProperties.Color
    else:
      LOGGER.warning("Unknown tag %s at line %s", tag, self.line_num)
      self.tag_stack.append((tag, False))
      return

    span = model.Span(self.parent.get_doc())
    span.set_style(style_prop, style_value)
    self.parent.push_child(span)
    self.parent = span
    self.tag_stack.append((tag, True))

  def handle_startendtag(self, tag, attrs):
    if tag.lower() == "br":
      self.handle_starttag(tag, attrs)
    else:
      super().handle_startendtag(tag, attrs)

  def handle_endtag(self, tag):
    if len(self.tag_stack) > 0:
      opened_tag, span_pushed = self.tag_stack.pop()
      if span_pushed:
        self.parent = self.parent.parent()
      if opened_tag != tag.lower():
        LOGGER.error("Closing tag <%s> at line %s does not match closet opened tag <%s>", tag, self.line_num, opened_tag)
    else:
      # this handles the case where tags are being closed without ever having been opened
      LOGGER.error("Unbalanced tag <%s> at line %s", tag, self.line_num)

  def handle_data(self, data):
    lines = data.split("\n")

    for i, line in enumerate(lines):
      if i > 0:
        self.parent.push_child(model.Br(self.parent.get_doc()))
      span = model.Span(self.parent.get_doc())
      span.push_child(model.Text(self.parent.get_doc(), line))
      self.parent.push_child(span)

class _State(Enum):
  COUNTER = 1
  TC = 2
  TEXT = 3
  TEXT_MORE = 4

_EMPTY_RE = re.compile(r"\s+")
_COUNTER_RE = re.compile(r"\d+")
_SRT_TS_RE = re.compile(r"(?P<hh>[0-9]{2,3}):(?P<mm>[0-9]{2}):(?P<ss>[0-9]{2}),(?P<ms>[0-9]{3})")
_TC_LINE_RE = re.compile(r"(?P<begin>[0-9]{2,3}:[0-9]{2}:[0-9]{2},[0-9]{3})\s+-->\s+(?P<end>[0-9]{2,3}:[0-9]{2}:[0-9]{2},[0-9]{3})")
_DEFAULT_FONT_STACK = ("Verdana", "Arial", "Tiresias", styles.GenericFontFamilyType.sansSerif)
_DEFAULT_FONT_SIZE = styles.LengthType(80, styles.LengthType.Units.pct)
_DEFAULT_OUTLINE_THICKNESS = styles.LengthType(5, styles.LengthType.Units.pct)
_DEFAULT_TEXT_COLOR = styles.NamedColors.white.value
_DEFAULT_OUTLINE_COLOR = styles.NamedColors.black.value
_DEFAULT_LINE_HEIGHT = styles.LengthType(125, styles.LengthType.Units.pct)
_DEFAULT_SAFE_AREA_PCT = 10

def srt_timecode_to_secs(srt_ts: str) -> typing.Optional[Fraction]:
  m = _SRT_TS_RE.fullmatch(srt_ts)

  if m:
    s = int(m.group('hh')) * 3600 + \
      int(m.group('mm')) * 60 + \
      int(m.group('ss'))

    return Fraction(s * 1000 + int(m.group('ms')), 1000)

  return None

def to_model(data_file: typing.IO, _config: SRTReaderConfiguration = None, progress_callback=lambda _: None):
  """Converts an SRT document to the data model"""

  extended_tags = _config.extended_tags if isinstance(_config, SRTReaderConfiguration) else False
  alignment_tags = _config.alignment_tags if isinstance(_config, SRTReaderConfiguration) else False

  # Cache for alignment-based regions
  alignment_regions_cache: typing.Dict[_SSAAlignment, model.Region] = {}

  doc = model.ContentDocument()

  # Create default region using an2 alignment (bottom, horizontal-center)
  region = _get_region_for_alignment(doc, _SSAAlignment.an2, alignment_regions_cache)

  body = model.Body(doc)
  # Only set body region if not using alignment_tags
  # When alignment_tags is enabled, paragraphs have their own regions and body
  # must not have a region set, otherwise ISD generation will prune content
  if not alignment_tags:
    body.set_region(region)

  doc.set_body(body)

  div = model.Div(doc)

  body.push_child(div)

  lines : str = data_file.readlines()

  state = _State.COUNTER
  current_p = None
 
  for line_index, line in enumerate(_none_terminated(lines)):

    if state is _State.COUNTER:
      if line is None:
        break

      if _EMPTY_RE.fullmatch(line):
        continue

      if _COUNTER_RE.search(line) is None:
        LOGGER.fatal("Missing subtitle counter at line %s", line_index)
        return None
      
      progress_callback(line_index/len(lines))

      state = _State.TC

      continue

    if state is _State.TC:
      if line is None:
        break

      m = _TC_LINE_RE.search(line)

      if m is None:
        LOGGER.fatal("Missing timecode at line %s", line_index)
        return None

      current_p = model.P(doc)

      current_p.set_begin(srt_timecode_to_secs(m.group('begin')))
      current_p.set_end(srt_timecode_to_secs(m.group('end')))

      subtitle_text = None
      state = _State.TEXT

      continue

    if state in (_State.TEXT, _State.TEXT_MORE):

      if line is None or _EMPTY_RE.fullmatch(line):
        state = _State.COUNTER

        if subtitle_text is None:
          LOGGER.warning("Ignoring cue due to a spurious blank line at line %s", line_index)
          continue

        subtitle_text = subtitle_text.strip('\r\n').replace(r"\n\r", "\n")

        # Extract and handle alignment tags if enabled
        if alignment_tags:
          alignment, subtitle_text = _extract_alignment(subtitle_text)
          if alignment is not None:
            aligned_region = _get_region_for_alignment(
              doc, alignment, alignment_regions_cache
            )
            current_p.set_region(aligned_region)

        if extended_tags:
          subtitle_text = subtitle_text\
            .replace(r"{b}", r"<b>")\
            .replace(r"{/b}", r"</b>")\
            .replace(r"{bold}", r"<b>")\
            .replace(r"{/bold}", r"</b>")\
            .replace(r"<bold>", r"<b>")\
            .replace(r"</bold>", r"</b>")\
            .replace(r"{i}", r"<i>")\
            .replace(r"{/i}", r"</i>")\
            .replace(r"{italic}", r"<i>")\
            .replace(r"{/italic}", r"</i>")\
            .replace(r"<italic>", r"<i>")\
            .replace(r"</italic>", r"</i>")\
            .replace(r"{u}", r"<u>")\
            .replace(r"{/u}", r"</u>")\
            .replace(r"{underline}", r"<u>")\
            .replace(r"{/underline}", r"</u>")\
            .replace(r"<underline>", r"<u>")\
            .replace(r"</underline>", r"</u>")

        parser = _TextParser(current_p, line_index)
        parser.feed(subtitle_text)
        parser.close()

        continue

      if state is _State.TEXT:
        div.push_child(current_p)
        subtitle_text = ""

      subtitle_text += line

      state = _State.TEXT_MORE

      continue

  return doc

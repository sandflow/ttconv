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

"""Unit tests for the Vtt writer"""

# pylint: disable=R0201,C0115,C0116,W0212

import io
import json
import os
import unittest
import xml.etree.ElementTree as et
from fractions import Fraction
from pathlib import Path

import ttconv.imsc.reader as imsc_reader
import ttconv.scc.reader as scc_reader
import ttconv.stl.reader as stl_reader
from ttconv.vtt.config import VTTWriterConfiguration
import ttconv.vtt.reader as vtt_reader
import ttconv.vtt.writer as vtt_writer
from ttconv.model import ContentDocument, Region, Body, Div, P, Span, Text, ContentElement
from ttconv.style_properties import StyleProperties, DisplayType


class VttWriterTest(unittest.TestCase):

  def test_vtt_writer(self):
    doc = ContentDocument()

    r1 = Region("r1", doc)
    doc.put_region(r1)

    r2 = Region("r2", doc)
    r2.set_begin(Fraction(2))
    r2.set_end(Fraction(4))
    doc.put_region(r2)

    body = Body(doc)
    doc.set_body(body)

    div = Div(doc)
    body.push_child(div)

    p = P(doc)
    p.set_region(r1)
    p.set_end(Fraction(2))
    div.push_child(p)

    span = Span(doc)
    span.push_child(Text(doc, "Lorem ipsum dolor sit amet,"))
    p.push_child(span)

    p = P(doc)
    p.set_region(r2)
    div.push_child(p)

    span = Span(doc)
    span.push_child(Text(doc, "consectetur adipiscing elit."))
    p.push_child(span)

    p = P(doc)
    p.set_region(r1)
    p.set_begin(Fraction(4))
    p.set_end(Fraction(6))
    div.push_child(p)

    span = Span(doc)
    span.push_child(Text(doc, "Pellentesque interdum lacinia sollicitudin."))
    p.push_child(span)

    expected_vtt = """WEBVTT

1
00:00:00.000 --> 00:00:02.000
Lorem ipsum dolor sit amet,

2
00:00:02.000 --> 00:00:04.000
consectetur adipiscing elit.

3
00:00:04.000 --> 00:00:06.000
Pellentesque interdum lacinia sollicitudin.
"""

    vtt_from_model = vtt_writer.from_model(doc, None)

    self.assertEqual(expected_vtt, vtt_from_model)

  def test_position(self):
    ttml_doc_str = """<?xml version="1.0" encoding="UTF-8"?>
<tt xml:lang="en-US" xmlns="http://www.w3.org/ns/ttml" xmlns:tts="http://www.w3.org/ns/ttml#styling" xmlns:ttp="http://www.w3.org/ns/ttml#parameter" xmlns:ttm="http://www.w3.org/ns/ttml#metadata" ttp:frameRate="24" ttp:frameRateMultiplier="1000 1001" ttp:profile="http://www.w3.org/ns/ttml/profile/imsc1/text" ttp:timeBase="media">
  <head>
    <styling>
      <style xml:id="style.center" tts:fontFamily="Arial" tts:fontSize="100%" tts:fontStyle="normal" tts:fontWeight="normal" tts:backgroundColor="transparent" tts:color="white" tts:textAlign="center"/>
    </styling>
    <layout>
      <region xml:id="region.after" tts:displayAlign="after" tts:backgroundColor="transparent" tts:origin="10% 10%" tts:extent="80% 80%"/>
      <region xml:id="region.before" tts:displayAlign="before" tts:backgroundColor="transparent" tts:origin="10% 10%" tts:extent="80% 80%"/>
    </layout>
  </head>
  <body>
    <div>
      <p style="style.center" region="region.after" begin="00:00:03:12" end="00:00:12:00">Only one or two short samples are needed<br/>to make sure the conversion basically works</p>
      <p style="style.center" region="region.before" begin="00:00:14:09" end="00:00:25:17">Cool, got it, will do it by end of next week.</p>
    </div>
  </body>
</tt>"""

    expected_vtt="""WEBVTT

1
00:00:03.500 --> 00:00:12.000 line:90%,end
Only one or two short samples are needed
to make sure the conversion basically works

2
00:00:14.375 --> 00:00:25.709 line:10%,start
Cool, got it, will do it by end of next week.
"""

    model = imsc_reader.to_model(et.ElementTree(et.fromstring(ttml_doc_str)))
    config = VTTWriterConfiguration()
    config.line_position = True
    vtt_from_model = vtt_writer.from_model(model, config)
    self.assertEqual(expected_vtt, vtt_from_model)

    config = VTTWriterConfiguration.parse(json.loads('{"line_position":true}'))
    vtt_from_model = vtt_writer.from_model(model, config)
    self.assertEqual(expected_vtt, vtt_from_model)

  def test_merge_identical_cues_across_regions(self):
    ttml = """<tt xmlns="http://www.w3.org/ns/ttml" xml:lang="en"
        xmlns:tts="http://www.w3.org/ns/ttml#styling">
      <head><layout>
        <region xml:id="bottom" tts:origin="0% 70%" tts:extent="100% 25%" tts:displayAlign="after"/>
        <region xml:id="side" tts:origin="5% 10%" tts:extent="20% 80%" tts:writingMode="tbrl"/>
      </layout></head>
      <body><div>
        <p region="bottom" begin="1s" end="3s">First</p>
        <p region="side" begin="2s" end="4s">Second</p>
      </div></body>
    </tt>"""
    doc = imsc_reader.to_model(et.ElementTree(et.fromstring(ttml)))
    config = VTTWriterConfiguration.parse(json.loads('{"line_position":true,"merge_identical_cues":true}'))
    self.assertEqual(vtt_writer.from_model(doc, config), """WEBVTT

1
00:00:01.000 --> 00:00:03.000 line:95%,end
First

2
00:00:02.000 --> 00:00:04.000 vertical:rl line:25%,end
Second
""")

  def test_merge_identical_cues_preserves_changes_and_gaps(self):
    ttml = """<tt xmlns="http://www.w3.org/ns/ttml" xml:lang="en"
        xmlns:tts="http://www.w3.org/ns/ttml#styling">
      <body><div>
        <p begin="1s" end="2s">Same</p>
        <p begin="2s" end="3s" tts:textAlign="center">Same</p>
        <p begin="3s" end="4s" tts:textAlign="center" tts:fontStyle="italic">Same</p>
        <p begin="5s" end="6s" tts:textAlign="center" tts:fontStyle="italic">Same</p>
      </div></body>
    </tt>"""
    doc = imsc_reader.to_model(et.ElementTree(et.fromstring(ttml)))
    config = VTTWriterConfiguration(text_align=True, merge_identical_cues=True, cue_id=False)
    result = vtt_writer.from_model(doc, config)
    self.assertEqual(result.count(" --> "), 4)
    self.assertIn("00:00:03.000 --> 00:00:04.000 align:center\n<i>Same</i>", result)
    self.assertIn("00:00:05.000 --> 00:00:06.000 align:center\n<i>Same</i>", result)

  def test_unbounded_final_regions(self):
    ttml = """<tt xmlns="http://www.w3.org/ns/ttml" xml:lang="en"
        xmlns:tts="http://www.w3.org/ns/ttml#styling">
      <head><layout>
        <region xml:id="bottom" tts:origin="0% 70%" tts:extent="100% 30%"/>
        <region xml:id="side" tts:origin="10% 10%" tts:extent="20% 60%" tts:writingMode="tbrl"/>
      </layout></head>
      <body><div>
        <p region="bottom" begin="1s">First</p>
        <p region="side" begin="2s">Second</p>
      </div></body>
    </tt>"""
    doc = imsc_reader.to_model(et.ElementTree(et.fromstring(ttml)))
    config = VTTWriterConfiguration()
    config.line_position = True
    result = vtt_writer.from_model(doc, config)

    self.assertEqual(result.count("00:00:01.000 --> 00:00:02.000"), 1)
    self.assertEqual(result.count("00:00:02.000 --> 00:00:12.000"), 2)
    self.assertIn("First", result)
    self.assertIn("Second", result)

    config.merge_identical_cues = True
    result = vtt_writer.from_model(doc, config)
    self.assertEqual(result.count(" --> "), 2)
    self.assertIn("00:00:01.000 --> 00:00:12.000", result)
    self.assertIn("00:00:02.000 --> 00:00:12.000", result)

  def test_vertical_position(self):
    ttml_doc_str = """<?xml version="1.0" encoding="UTF-8"?>
<tt xml:lang="en-US" xmlns="http://www.w3.org/ns/ttml" xmlns:tts="http://www.w3.org/ns/ttml#styling" xmlns:ttp="http://www.w3.org/ns/ttml#parameter" xmlns:ttm="http://www.w3.org/ns/ttml#metadata" ttp:frameRate="24" ttp:frameRateMultiplier="1000 1001" ttp:profile="http://www.w3.org/ns/ttml/profile/imsc1/text" ttp:timeBase="media">
  <head>
    <layout>
      <region xml:id="tbrl.before" tts:writingMode="tbrl" tts:displayAlign="before" tts:origin="10% 20%" tts:extent="30% 60%"/>
      <region xml:id="tbrl.after" tts:writingMode="tbrl" tts:displayAlign="after" tts:origin="10% 20%" tts:extent="30% 60%"/>
      <region xml:id="tblr.before" tts:writingMode="tblr" tts:displayAlign="before" tts:origin="10% 20%" tts:extent="30% 60%"/>
      <region xml:id="tblr.center" tts:writingMode="tblr" tts:displayAlign="center" tts:origin="10% 20%" tts:extent="30% 60%"/>
    </layout>
  </head>
  <body>
    <div>
      <p region="tbrl.before" begin="00:00:01:00" end="00:00:02:00">A</p>
      <p region="tbrl.after" begin="00:00:03:00" end="00:00:04:00">B</p>
      <p region="tblr.before" begin="00:00:05:00" end="00:00:06:00">C</p>
      <p region="tblr.center" begin="00:00:07:00" end="00:00:08:00">D</p>
    </div>
  </body>
</tt>"""

    model = imsc_reader.to_model(et.ElementTree(et.fromstring(ttml_doc_str)))

    config = VTTWriterConfiguration()
    config.line_position = True
    vtt_from_model = vtt_writer.from_model(model, config)
    self.assertEqual("""WEBVTT

1
00:00:01.000 --> 00:00:02.000 vertical:rl line:40%,end
A

2
00:00:03.000 --> 00:00:04.000 vertical:rl line:10%,start
B

3
00:00:05.000 --> 00:00:06.000 vertical:lr line:10%,start
C

4
00:00:07.000 --> 00:00:08.000 vertical:lr line:25%,center
D
""", vtt_from_model)

    vtt_from_model = vtt_writer.from_model(model, VTTWriterConfiguration())
    self.assertEqual("""WEBVTT

1
00:00:01.000 --> 00:00:02.000 vertical:rl
A

2
00:00:03.000 --> 00:00:04.000 vertical:rl
B

3
00:00:05.000 --> 00:00:06.000 vertical:lr
C

4
00:00:07.000 --> 00:00:08.000 vertical:lr
D
""", vtt_from_model)

  def test_align(self):
    ttml_doc_str = """<?xml version="1.0" encoding="UTF-8"?>
<tt xml:lang="en-US" xmlns="http://www.w3.org/ns/ttml" xmlns:tts="http://www.w3.org/ns/ttml#styling" xmlns:ttp="http://www.w3.org/ns/ttml#parameter" xmlns:ttm="http://www.w3.org/ns/ttml#metadata" ttp:frameRate="24" ttp:frameRateMultiplier="1000 1001" ttp:profile="http://www.w3.org/ns/ttml/profile/imsc1/text" ttp:timeBase="media">
  <head>
    <styling>
      <style xml:id="style.center" tts:fontFamily="Arial" tts:fontSize="100%" tts:fontStyle="normal" tts:fontWeight="normal" tts:backgroundColor="transparent" tts:color="white" tts:textAlign="center"/>
      <style xml:id="style.start" tts:fontFamily="Arial" tts:fontSize="100%" tts:fontStyle="normal" tts:fontWeight="normal" tts:backgroundColor="transparent" tts:color="white" tts:textAlign="start"/>
      <style xml:id="style.end" tts:fontFamily="Arial" tts:fontSize="100%" tts:fontStyle="normal" tts:fontWeight="normal" tts:backgroundColor="transparent" tts:color="white" tts:textAlign="end"/>
    </styling>
    <layout>
      <region xml:id="lr"                      tts:backgroundColor="transparent" tts:origin="10% 10%" tts:extent="80% 80%"/>
      <region xml:id="rl" tts:writingMode="rl" tts:backgroundColor="transparent" tts:origin="10% 10%" tts:extent="80% 80%"/>
    </layout>
  </head>
  <body>
    <div>
      <p style="style.center" region="lr" begin="00:00:03:12" end="00:00:12:00">Only one or two short samples are needed<br/>to make sure the conversion basically works</p>
      <p style="style.start" region="lr" begin="00:00:14:09" end="00:00:25:17">Cool, got it, will do it by end of next week.</p>
      <p style="style.end" region="lr" begin="00:00:26:00" end="00:00:28:00">Yes.</p>
      <p style="style.end" region="rl" begin="00:00:29:00" end="00:00:31:00">Good.</p>
    </div>
  </body>
</tt>"""

    expected_vtt="""WEBVTT

1
00:00:03.500 --> 00:00:12.000 align:center
Only one or two short samples are needed
to make sure the conversion basically works

2
00:00:14.375 --> 00:00:25.709 align:left
Cool, got it, will do it by end of next week.

3
00:00:26.000 --> 00:00:28.000 align:right
Yes.

4
00:00:29.000 --> 00:00:31.000 align:left
Good.
"""

    model = imsc_reader.to_model(et.ElementTree(et.fromstring(ttml_doc_str)))
    config = VTTWriterConfiguration()
    config.text_align = True
    vtt_from_model = vtt_writer.from_model(model, config)
    self.assertEqual(expected_vtt, vtt_from_model)

    config = VTTWriterConfiguration.parse(json.loads('{"text_align":true}'))
    vtt_from_model = vtt_writer.from_model(model, config)
    self.assertEqual(expected_vtt, vtt_from_model)

  def test_cue_id(self):
    ttml_doc_str = """<?xml version="1.0" encoding="UTF-8"?>
<tt xml:lang="en-US" xmlns="http://www.w3.org/ns/ttml" xmlns:ttp="http://www.w3.org/ns/ttml#parameter" ttp:frameRate="24" ttp:frameRateMultiplier="1000 1001">
  <body>
    <div>
      <p begin="00:00:03:12" end="00:00:12:00">Only one or two short samples are needed<br/>to make sure the conversion basically works</p>
      <p begin="00:00:14:09" end="00:00:25:17">Cool, got it, will do it by end of next week.</p>
    </div>
  </body>
</tt>"""

    expected_vtt="""WEBVTT

00:00:03.500 --> 00:00:12.000
Only one or two short samples are needed
to make sure the conversion basically works

00:00:14.375 --> 00:00:25.709
Cool, got it, will do it by end of next week.
"""

    model = imsc_reader.to_model(et.ElementTree(et.fromstring(ttml_doc_str)))
    config = VTTWriterConfiguration()
    config.cue_id = False
    vtt_from_model = vtt_writer.from_model(model, config)
    self.assertEqual(expected_vtt, vtt_from_model)

    config = VTTWriterConfiguration.parse(json.loads('{"cue_id":false}'))
    vtt_from_model = vtt_writer.from_model(model, config)
    self.assertEqual(expected_vtt, vtt_from_model)

  def test_scc_test_suite(self):
    for root, _subdirs, files in os.walk("src/test/resources/scc"):
      for filename in files:
        (name, ext) = os.path.splitext(filename)
        if ext == ".scc":
          with self.subTest(name):
            path = os.path.join(root, filename)
            scc_content = Path(path).read_text()
            test_model = scc_reader.to_model(scc_content)
            vtt_from_model = vtt_writer.from_model(test_model, None)
            self.assertTrue(len(vtt_from_model) > 0, msg=f"Could not convert {path}")
            self._check_output_vtt(test_model, vtt_from_model, path)

  def test_irt_stl_test_suite(self):
    for root, _subdirs, files in os.walk("src/test/resources/stl/irt"):
      for filename in files:
        (name, ext) = os.path.splitext(filename)
        if ext == ".stl":
          with self.subTest(name):
            path = os.path.join(root, filename)
            with open(path, "rb") as stl_content:
              test_model = stl_reader.to_model(stl_content)
            vtt_from_model = vtt_writer.from_model(test_model, None)
            self.assertTrue(len(vtt_from_model) > 0, msg=f"Could not convert {path}")
            self._check_output_vtt(test_model, vtt_from_model, path)

  def test_sandflow_stl_test_suite(self):
    for root, _subdirs, files in os.walk("src/test/resources/stl/sandflow"):
      for filename in files:
        (name, ext) = os.path.splitext(filename)
        if ext == ".stl":
          with self.subTest(name):
            path = os.path.join(root, filename)
            with open(path, "rb") as stl_content:
              test_model = stl_reader.to_model(stl_content)
            vtt_from_model = vtt_writer.from_model(test_model, None)
            self.assertTrue(len(vtt_from_model) > 0, msg=f"Could not convert {path}")
            self._check_output_vtt(test_model, vtt_from_model, path)

  def test_imsc_1_test_suite(self):
    for root, _subdirs, files in os.walk("src/test/resources/ttml/imsc-tests/imsc1/ttml"):
      for filename in files:
        (name, ext) = os.path.splitext(filename)
        if ext == ".ttml":
          with self.subTest(name):
            path = os.path.join(root, filename)
            tree = et.parse(path)
            test_model = imsc_reader.to_model(tree)
            vtt_from_model = vtt_writer.from_model(test_model, None)
            self._check_output_vtt(test_model, vtt_from_model, path)

  def test_ruby(self):
    for root, _subdirs, files in os.walk("src/test/resources/ttml/ruby"):
      for filename in files:
        (name, ext) = os.path.splitext(filename)
        if ext == ".ttml":
          with self.subTest(name):
            test_model = imsc_reader.to_model(et.parse(os.path.join(root, filename)))

            vtt_from_model = vtt_writer.from_model(test_model, None)
            expected_vtt = Path("src/test/resources/vtt-references", name + ".vtt").read_text(encoding="utf-8")
            self.assertEqual(expected_vtt, vtt_from_model)

  def test_ruby_multiple_rtc(self):
    test_model = imsc_reader.to_model(et.parse("src/test/resources/ttml/ruby/ruby_position_double_sided.ttml"))

    with self.assertLogs(vtt_writer.LOGGER, level="ERROR") as logs:
      vtt_writer.from_model(test_model, None)

    self.assertEqual(1, len(logs.records))

  def test_ruby_unmatched_rt(self):
    ttml_doc_str = """<tt xml:lang="ja" xmlns="http://www.w3.org/ns/ttml" xmlns:tts="http://www.w3.org/ns/ttml#styling">
<body><div><p begin="0s" end="2s"><span tts:ruby="container">
<span tts:ruby="baseContainer"><span tts:ruby="base">漢</span></span>
<span tts:ruby="textContainer"><span tts:ruby="text">かん</span><span tts:ruby="text">じ</span></span>
</span></p></div></body></tt>"""

    test_model = imsc_reader.to_model(et.ElementTree(et.fromstring(ttml_doc_str)))

    with self.assertLogs(vtt_writer.LOGGER, level="ERROR") as logs:
      vtt_from_model = vtt_writer.from_model(test_model, None)

    self.assertEqual(1, len(logs.records))
    self.assertIn("<ruby>漢<rt>かん</rt></ruby>\n", vtt_from_model)
    self.assertNotIn("じ", vtt_from_model)

  def test_ruby_rp(self):
    test_model = imsc_reader.to_model(et.parse("src/test/resources/ttml/ruby/ruby_rp.ttml"))

    with self.assertLogs(vtt_writer.LOGGER, level="ERROR") as logs:
      vtt_writer.from_model(test_model, None)

    self.assertEqual(4, len(logs.records))

  @unittest.skip("Too long to process")
  def test_imsc_1_1_test_suite(self):
    for root, _subdirs, files in os.walk("src/test/resources/ttml/imsc-tests/imsc1_1/ttml"):
      for filename in files:
        (name, ext) = os.path.splitext(filename)
        if ext == ".ttml":
          with self.subTest(name):
            path = os.path.join(root, filename)
            tree = et.parse(path)
            test_model = imsc_reader.to_model(tree)
            vtt_from_model = vtt_writer.from_model(test_model, None)
            self._check_output_vtt(test_model, vtt_from_model, path)

  @unittest.skip("IMSC 1.2 is not supported")
  def test_imsc_1_2_test_suite(self):
    for root, _subdirs, files in os.walk("src/test/resources/ttml/imsc-tests/imsc1_2/ttml"):
      for filename in files:
        (name, ext) = os.path.splitext(filename)
        if ext == ".ttml":
          with self.subTest(name):
            path = os.path.join(root, filename)
            tree = et.parse(path)
            test_model = imsc_reader.to_model(tree)
            vtt_from_model =vtt_writer.from_model(test_model, None)
            self._check_output_vtt(test_model, vtt_from_model, path)

  @unittest.skip("IMSC 1.3 is not supported")
  def test_imsc_1_3_test_suite(self):
    for root, _subdirs, files in os.walk("src/test/resources/ttml/imsc-tests/imsc1_3/ttml"):
      for filename in files:
        (name, ext) = os.path.splitext(filename)
        if ext == ".ttml":
          with self.subTest(name):
            path = os.path.join(root, filename)
            tree = et.parse(path)
            test_model = imsc_reader.to_model(tree)
            vtt_from_model =vtt_writer.from_model(test_model, None)
            self._check_output_vtt(test_model, vtt_from_model, path)
  #
  # Utility functions
  #

  def _has_child_paragraphs(self, element: ContentElement) -> bool:
    has_paragraphs = False

    for child in element:
      if child.get_style(StyleProperties.Display) is DisplayType.none and not list(child.iter_animation_steps()):
        continue

      if isinstance(child, P):
        return True

      if isinstance(child, Div):
        has_paragraphs = self._has_child_paragraphs(child)

    return has_paragraphs

  def _has_document_paragraphs(self, doc: ContentDocument) -> bool:
    body = doc.get_body()

    if body is None:
      return False

    paragraphs = False

    for child in body:
      if self._has_child_paragraphs(child):
        return True

    return paragraphs

  def _check_output_vtt(self, model: ContentDocument, vtt: str, path: str):
    if self._has_document_paragraphs(model):
      self.assertTrue(len(vtt) > 0, msg=f"Could not convert {path}")
    else:
      self.assertEqual(8, len(vtt), msg=f"Could not convert {path}")

  def test_empty_isds(self):
    tree = et.parse('src/test/resources/ttml/imsc-tests/imsc1/ttml/timing/BasicTiming010.ttml')
    doc = imsc_reader.to_model(tree)
    srt_from_model = vtt_writer.from_model(doc)

    self.assertEqual(srt_from_model, """WEBVTT

1
00:00:10.000 --> 00:00:24.400
This text must appear at 10 seconds and disappear at 24.4 seconds

2
00:00:25.000 --> 00:00:35.000
This text must appear at 25 seconds and disappear at 35 seconds
""")

  def test_text_italic(self):
    ttml_doc_str = """<?xml version="1.0" encoding="UTF-8"?>
<tt xml:lang="en-US" xmlns="http://www.w3.org/ns/ttml" xmlns:tts="http://www.w3.org/ns/ttml#styling">
  <body>
    <div>
      <p tts:fontStyle="italic" begin="00:00:00:00" end="00:00:01:00">Lorem</p>
    </div>
  </body>
</tt>"""

    ttml_doc = et.ElementTree(et.fromstring(ttml_doc_str))
    doc = imsc_reader.to_model(ttml_doc)

    vtt_from_model = vtt_writer.from_model(doc)

    self.assertEqual(vtt_from_model, """WEBVTT

1
00:00:00.000 --> 00:00:01.000
<i>Lorem</i>
""")

  def test_inherited_italic(self):
    ttml_doc_str = """<?xml version="1.0" encoding="UTF-8"?>
<tt xml:lang="en-US" xmlns="http://www.w3.org/ns/ttml" xmlns:tts="http://www.w3.org/ns/ttml#styling">
  <body>
    <div>
      <p begin="00:00:00:00" end="00:00:01:00">
        <span tts:fontStyle="italic">
            <span>Lorem</span>
        </span>
      </p>
    </div>
  </body>
</tt>"""

    ttml_doc = et.ElementTree(et.fromstring(ttml_doc_str))
    doc = imsc_reader.to_model(ttml_doc)

    vtt_from_model = vtt_writer.from_model(doc)

    self.assertEqual(vtt_from_model, """WEBVTT

1
00:00:00.000 --> 00:00:01.000
<i>Lorem</i>
""")

  def test_mixed_normal_italic(self):
    ttml_doc_str = """<?xml version="1.0" encoding="UTF-8"?>
<tt xmlns="http://www.w3.org/ns/ttml"
    xmlns:tts="http://www.w3.org/ns/ttml#styling">
  <body>
    <div>
      <p begin="00:00:01.000" end="00:00:02.000"><span tts:fontStyle="italic">A<span tts:fontStyle="normal">B</span>C</span></p>
    </div>
  </body>
</tt>"""

    ttml_doc = et.ElementTree(et.fromstring(ttml_doc_str))
    doc = imsc_reader.to_model(ttml_doc)

    vtt_from_model = vtt_writer.from_model(doc)

    self.assertEqual(vtt_from_model, """WEBVTT

1
00:00:01.000 --> 00:00:02.000
<i>A</i>B<i>C</i>
""")

  def test_color_tag_closed(self):
    ttml_doc_str = """<?xml version="1.0" encoding="UTF-8"?>
<tt xmlns="http://www.w3.org/ns/ttml"
    xmlns:tts="http://www.w3.org/ns/ttml#styling">
  <body>
    <div>
      <p begin="00:00:01.000" end="00:00:02.000"><span tts:color="red">A</span>B</p>
    </div>
  </body>
</tt>"""

    ttml_doc = et.ElementTree(et.fromstring(ttml_doc_str))
    doc = imsc_reader.to_model(ttml_doc)

    vtt_from_model = vtt_writer.from_model(doc)

    self.assertEqual(vtt_from_model, """WEBVTT

STYLE
::cue {
  background-color: transparent;
}
::cue(.red) {
  color: #ff0000ff;
}

1
00:00:01.000 --> 00:00:02.000
<c.red>A</c>B
""")

  def test_underline(self):
    ttml_doc_str = """<?xml version="1.0" encoding="UTF-8"?>
<tt xml:lang="en-US" xmlns="http://www.w3.org/ns/ttml" xmlns:tts="http://www.w3.org/ns/ttml#styling">
  <body>
    <div>
      <p begin="00:00:00:00" end="00:00:01:00">
        <span tts:textDecoration="underline">
            <span>Lorem</span>
        </span>
      </p>
    </div>
  </body>
</tt>"""

    ttml_doc = et.ElementTree(et.fromstring(ttml_doc_str))
    doc = imsc_reader.to_model(ttml_doc)

    vtt_from_model = vtt_writer.from_model(doc)

    self.assertEqual(vtt_from_model, """WEBVTT

1
00:00:00.000 --> 00:00:01.000
<u>Lorem</u>
""")

  def test_noUnderline(self):
    ttml_doc_str = """<tt xmlns="http://www.w3.org/ns/ttml"
    xmlns:tts="http://www.w3.org/ns/ttml#styling">
  <body>
    <div>
      <p begin="00:00:01.000" end="00:00:02.000"><span tts:textDecoration="underline">A<span tts:textDecoration="noUnderline">B</span>C</span></p>
    </div>
  </body>
</tt>"""

    ttml_doc = et.ElementTree(et.fromstring(ttml_doc_str))
    doc = imsc_reader.to_model(ttml_doc)

    vtt_from_model = vtt_writer.from_model(doc)

    self.assertEqual(vtt_from_model, """WEBVTT

1
00:00:01.000 --> 00:00:02.000
<u>A</u>B<u>C</u>
""")

  def test_escaped_text(self):
    ttml_doc_str = """<?xml version="1.0" encoding="UTF-8"?>
<tt xml:lang="en-US" xmlns="http://www.w3.org/ns/ttml" xmlns:tts="http://www.w3.org/ns/ttml#styling">
  <body>
    <div>
      <p begin="00:00:01:00" end="00:00:02:00">I &lt;3 <span tts:fontStyle="italic">R&amp;D</span></p>
      <p begin="00:00:02:00" end="00:00:03:00">a --&gt; b &amp;lt; c</p>
      <p begin="00:00:03:00" end="00:00:04:00">&gt;&gt; ANNA: a <span>--</span><span>&gt;</span> b</p>
      <p begin="00:00:04:00" end="00:00:05:00">3 &gt; 2</p>
    </div>
  </body>
</tt>"""

    ttml_doc = et.ElementTree(et.fromstring(ttml_doc_str))
    doc = imsc_reader.to_model(ttml_doc)

    vtt_from_model = vtt_writer.from_model(doc)

    self.assertEqual(vtt_from_model, """WEBVTT

1
00:00:01.000 --> 00:00:02.000
I &lt;3 <i>R&amp;D</i>

2
00:00:02.000 --> 00:00:03.000
a --&gt; b &amp;lt; c

3
00:00:03.000 --> 00:00:04.000
>> ANNA: a --&gt; b

4
00:00:04.000 --> 00:00:05.000
3 > 2
""")

    # the text is unchanged when read back

    texts = [
      "".join(e.get_text() for e in p.dfs_iterator() if isinstance(e, Text))
      for p in vtt_reader.to_model(io.StringIO(vtt_from_model)).get_body().dfs_iterator() if isinstance(p, P)
    ]

    self.assertEqual(texts, ["I <3 R&D", "a --> b &lt; c", ">> ANNA: a --> b", "3 > 2"])

if __name__ == '__main__':
  unittest.main()

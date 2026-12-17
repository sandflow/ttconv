#!/usr/bin/env python
# -*- coding: UTF-8 -*-

# Copyright (c) Sandflow Consulting LLC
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

'''Unit tests for the NBCU-053 validator'''

import io
import json
import unittest
from fractions import Fraction

from ttconv.imsc.validator.event_handler import EventHandler
from ttconv.imsc.validator.nbcu053.model import AspectRatio, PermittedFrameRate, NBCU053ValidatorConfiguration, validate, \
  _is_character_based_lang

class FrameRateTests(unittest.TestCase):

  def test_values(self):
    self.assertEqual(
      [(r.nominal_frame_rate, r.frame_rate_multiplier, r.text) for r in PermittedFrameRate],
      [(24, Fraction(1000, 1001), "23.98"), (25, Fraction(1), "25"), (30, Fraction(1000, 1001), "29.97")]
    )

  def test_from_text(self):
    for rate in PermittedFrameRate:
      self.assertIs(PermittedFrameRate.from_text(rate.text), rate)
    for bad in ("30", "23.976", "25.0", "", "abc"):
      with self.subTest(bad):
        with self.assertRaises(ValueError):
          PermittedFrameRate.from_text(bad)

class CharacterBasedLanguageTests(unittest.TestCase):

  def test_character_based_languages(self):
    # Cantonese (Hong Kong), Japanese, Korean, Arabic, Trad Mandarin (Taiwan), Thai
    for lang in ("ja", "ja-JP", "ko", "ar", "ar-EG", "th", "yue", "yue-HK", "zh", "zh-HK", "zh-TW", "zh-Hant", "zh-Hant-TW",
                 "zh-CN", "zh-Hans", "cmn-Hant-TW", "zh-yue", "ZH-hant"):
      with self.subTest(lang):
        self.assertTrue(_is_character_based_lang(lang))

  def test_other_languages(self):
    for lang in ("en", "ca", "eu", "sk", "he", "hi", "", None):
      with self.subTest(lang):
        self.assertFalse(_is_character_based_lang(lang))

class NBCU053ValidatorConfigurationTests(unittest.TestCase):

  def test_name(self):
    self.assertEqual(NBCU053ValidatorConfiguration.name(), "nbcu053")

  def test_all_fields(self):
    config = NBCU053ValidatorConfiguration.parse({"frame_rate": "23.98", "hdr": True, "aspect_ratio": "2.39"})
    self.assertEqual(config.frame_rate, PermittedFrameRate.FPS_23_98)
    self.assertTrue(config.hdr)
    self.assertEqual(config.aspect_ratio, AspectRatio.RATIO_2_39)

  def test_defaults(self):
    config = NBCU053ValidatorConfiguration.parse({"aspect_ratio": "1.78"})
    self.assertEqual(config.aspect_ratio, AspectRatio.RATIO_1_78)
    self.assertIsNone(config.frame_rate)
    self.assertFalse(config.hdr)

  def test_frame_rates(self):
    for frame_rate, expected in (("23.98", PermittedFrameRate.FPS_23_98), ("25", PermittedFrameRate.FPS_25), ("29.97", PermittedFrameRate.FPS_29_97)):
      with self.subTest(frame_rate):
        self.assertEqual(NBCU053ValidatorConfiguration.parse({"frame_rate": frame_rate, "aspect_ratio": "1.78"}).frame_rate, expected)

  def test_aspect_ratio_values_have_two_decimals(self):
    for ratio in AspectRatio:
      with self.subTest(ratio.value):
        self.assertRegex(ratio.value, r"^\d\.\d\d$")

  def test_aspect_ratios(self):
    for ratio in AspectRatio:
      with self.subTest(ratio.value):
        self.assertEqual(NBCU053ValidatorConfiguration.parse({"frame_rate": "25", "aspect_ratio": ratio.value}).aspect_ratio, ratio)

  def test_aspect_ratio_is_required(self):
    for config in ({}, {"frame_rate": "25", "hdr": True}, json.loads('{"frame_rate": "25", "aspect_ratio": null}')):
      with self.subTest(config):
        with self.assertRaises(ValueError) as cm:
          NBCU053ValidatorConfiguration.parse(config)
        self.assertIn("aspect_ratio", cm.exception.args)

  def test_frame_rate_is_optional(self):
    # the frame rate is then inferred from the document
    self.assertIsNone(NBCU053ValidatorConfiguration.parse({"hdr": True, "aspect_ratio": "2.39"}).frame_rate)
    self.assertIsNone(NBCU053ValidatorConfiguration.parse(json.loads('{"frame_rate": null, "aspect_ratio": "2.39"}')).frame_rate)

  def test_bad_values(self):
    # frame_rate and aspect_ratio are strings from a known set: no number, and no other way of writing them
    for bad_frame_rate in (30, "30", "abc", ["25"], 25, 25.0, 23.98, "25.0", " 25", "23.976", True):
      with self.subTest(frame_rate=bad_frame_rate):
        with self.assertRaisesRegex(ValueError, "frame_rate shall be one of"):
          NBCU053ValidatorConfiguration.parse({"frame_rate": bad_frame_rate, "aspect_ratio": "2.39"})

    # only the two-decimal strings are accepted: no other number of decimals, and no "w:h" ratios
    for bad_aspect_ratio in (2.39, 2.4, 1, "2.4", "1", "1.0", "2.390", "0.8", True, ["2.39"], 3, "3", "wide",
                             "9:16", "4:5", "1:1", "16:9", "16/9"):
      with self.subTest(aspect_ratio=bad_aspect_ratio):
        with self.assertRaisesRegex(ValueError, "aspect_ratio shall be one of"):
          NBCU053ValidatorConfiguration.parse({"frame_rate": "25", "aspect_ratio": bad_aspect_ratio})

class _ErrorCollector(EventHandler):
  '''Collects the error messages of a validation'''

  def __init__(self):
    self.errors = []

  def error(self, msg: str, *args):
    self.errors.append(msg % args if args else msg)

  def info(self, msg: str, *args):
    pass

class NBCU053ValidatorDocumentTests(unittest.TestCase):

  _CONFIG_2398_HDR = NBCU053ValidatorConfiguration(
    frame_rate=PermittedFrameRate.FPS_23_98, hdr=True, aspect_ratio=AspectRatio.RATIO_2_39
  )
  _CONFIG_25_SDR = NBCU053ValidatorConfiguration(frame_rate=PermittedFrameRate.FPS_25, aspect_ratio=AspectRatio.RATIO_1_78)

  def _validate(self, path: str, config: NBCU053ValidatorConfiguration):
    errors = _ErrorCollector()
    with open(path, "rb") as f:
      return validate(f, config, errors), errors.errors

  def assertValid(self, path: str, config: NBCU053ValidatorConfiguration):
    self.assertEqual(self._validate(path, config), (True, []))

  def assertInvalid(self, path: str, config: NBCU053ValidatorConfiguration, expected_error: str):
    is_valid, errors = self._validate(path, config)
    self.assertFalse(is_valid)
    self.assertTrue(any(expected_error in error for error in errors), errors)

  def test_25_sdr_doc(self):
    self.assertValid("src/test/resources/ttml/nbcu/valid/nbcu053-25-sdr.ttml", self._CONFIG_25_SDR)

  def test_25_hdr_doc(self):
    self.assertValid(
      "src/test/resources/ttml/nbcu/valid/nbcu053-25-hdr.ttml",
      NBCU053ValidatorConfiguration(frame_rate=PermittedFrameRate.FPS_25, hdr=True, aspect_ratio=AspectRatio.RATIO_2_39)
    )

  def test_2398_hdr_ja_doc(self):
    self.assertValid("src/test/resources/ttml/nbcu/valid/nbcu053-2398-hdr-ja.ttml", self._CONFIG_2398_HDR)

  def test_2398_hdr_ja_doc_inferred_frame_rate(self):
    self.assertValid(
      "src/test/resources/ttml/nbcu/valid/nbcu053-2398-hdr-ja.ttml",
      NBCU053ValidatorConfiguration(hdr=True, aspect_ratio=AspectRatio.RATIO_2_39)
    )

  def test_missing_config(self):
    with open("src/test/resources/ttml/nbcu/valid/nbcu053-2398-hdr-ja.ttml", "rb") as f:
      with self.assertRaises(ValueError):
        validate(f, None)

  def test_missing_aspect_ratio_param(self):
    with open("src/test/resources/ttml/nbcu/valid/nbcu053-2398-hdr-ja.ttml", "rb") as f:
      with self.assertRaisesRegex(ValueError, "aspect_ratio"):
        validate(f, NBCU053ValidatorConfiguration(frame_rate=PermittedFrameRate.FPS_23_98, hdr=True, aspect_ratio=None))

  def test_2398_hdr_ja_unexpected_aspect_ratio_param(self):
    self.assertInvalid(
      "src/test/resources/ttml/nbcu/valid/nbcu053-2398-hdr-ja.ttml",
      NBCU053ValidatorConfiguration(frame_rate=PermittedFrameRate.FPS_23_98, hdr=True, aspect_ratio=AspectRatio.RATIO_1_78),
      "ttp:displayAspectRatio SHALL be within 1% of the aspect_ratio parameter '1.78', found '239 100' ('2.39')"
    )

  def test_display_aspect_ratio_tolerance(self):
    # ttp:displayAspectRatio is within 1% of the aspect_ratio parameter
    with open("src/test/resources/ttml/nbcu/valid/nbcu053-2398-hdr-ja.ttml", "rb") as f:
      doc = f.read()
    self.assertEqual(doc.count(b'ttp:displayAspectRatio="239 100"'), 1)

    for dar, aspect_ratio, expected in (
      ("239 100", AspectRatio.RATIO_2_39, True),
      ("2048 858", AspectRatio.RATIO_2_39, True),    # 2.387
      ("12 5", AspectRatio.RATIO_2_39, True),        # 2.40
      ("239 100", AspectRatio.RATIO_2_40, True),
      ("235 100", AspectRatio.RATIO_2_39, False),
      ("16 9", AspectRatio.RATIO_1_78, True),        # 1.778
      ("1920 1080", AspectRatio.RATIO_1_78, True),
      ("185 100", AspectRatio.RATIO_1_78, False),
      ("4096 2160", AspectRatio.RATIO_1_90, True),   # 1.896
      ("11 8", AspectRatio.RATIO_1_37, True),        # 1.375
      ("5 3", AspectRatio.RATIO_1_66, True),         # 1.667
      ("8 3", AspectRatio.RATIO_2_66, True),         # 2.667
      ("4 3", AspectRatio.RATIO_1_33, True),         # 1.333
      ("9 16", AspectRatio.RATIO_0_56, True),        # 0.5625
      ("202 100", AspectRatio.RATIO_2_00, True),     # exactly 1%
      ("198 100", AspectRatio.RATIO_2_00, True),     # exactly 1%
      ("2021 1000", AspectRatio.RATIO_2_00, False),  # 1.05%
      ("1979 1000", AspectRatio.RATIO_2_00, False),  # 1.05%
    ):
      with self.subTest(dar=dar, aspect_ratio=aspect_ratio.value):
        errors = _ErrorCollector()
        config = NBCU053ValidatorConfiguration(frame_rate=PermittedFrameRate.FPS_23_98, hdr=True, aspect_ratio=aspect_ratio)
        is_valid = validate(io.BytesIO(doc.replace(b'"239 100"', f'"{dar}"'.encode())), config, errors)
        self.assertEqual(is_valid, expected, errors.errors)
        if not expected:
          self.assertTrue(any("ttp:displayAspectRatio SHALL be within 1%" in e for e in errors.errors), errors.errors)

  def test_2398_hdr_ja_bad_display_aspect_ratio_doc(self):
    self.assertInvalid(
      "src/test/resources/ttml/nbcu/invalid/nbcu053-2398-hdr-ja-bad-display-aspect-ratio.ttml",
      self._CONFIG_2398_HDR,
      "ttp:displayAspectRatio SHALL be within 1% of the aspect_ratio parameter '2.39', found '185 100' ('1.85')"
    )

  def test_2398_hdr_ja_missing_display_aspect_ratio_doc(self):
    self.assertInvalid(
      "src/test/resources/ttml/nbcu/invalid/nbcu053-2398-hdr-ja-missing-display-aspect-ratio.ttml",
      self._CONFIG_2398_HDR,
      "ttp:displayAspectRatio SHALL be present on the <tt> element"
    )

  def test_2398_hdr_ja_tt_origin_doc(self):
    # tts:origin on <tt> is already rejected by the IMSC 1.1 model, before the NBCU-053 constraints are checked
    self.assertInvalid(
      "src/test/resources/ttml/nbcu/invalid/nbcu053-2398-hdr-ja-tt-origin.ttml",
      self._CONFIG_2398_HDR,
      "origin is prohibited on <tt>"
    )

  def test_2398_hdr_ja_tt_extent_doc(self):
    self.assertInvalid(
      "src/test/resources/ttml/nbcu/invalid/nbcu053-2398-hdr-ja-tt-extent.ttml",
      self._CONFIG_2398_HDR,
      "tts:extent SHALL NOT be present on the <tt> element, found '1920px 1080px'"
    )

  def test_2398_hdr_ja_bad_vertical_id_doc(self):
    self.assertInvalid(
      "src/test/resources/ttml/nbcu/invalid/nbcu053-2398-hdr-ja-bad-vertical-id.ttml",
      self._CONFIG_2398_HDR,
      "Region 'Region_Right_Vertical': tts:writingMode SHALL be 'tbrl'"
    )

  def test_2398_hdr_ja_bad_vertical_writingmode_doc(self):
    self.assertInvalid(
      "src/test/resources/ttml/nbcu/invalid/nbcu053-2398-hdr-ja-bad-vertical-writingmode.ttml",
      self._CONFIG_2398_HDR,
      "Region 'Region_Vertical_Right': tts:writingMode SHALL be 'tbrl'"
    )

  def test_2398_hdr_ja_bad_framerate_doc(self):
    self.assertInvalid(
      "src/test/resources/ttml/nbcu/invalid/nbcu053-2398-hdr-ja-bad-framerate.ttml",
      self._CONFIG_2398_HDR,
      "is not one of the permitted values"
    )

  def test_2398_hdr_ja_bad_frameratemultiplier_doc(self):
    self.assertInvalid(
      "src/test/resources/ttml/nbcu/invalid/nbcu053-2398-hdr-ja-bad-frameratemultiplier.ttml",
      self._CONFIG_2398_HDR,
      "is not one of the permitted values"
    )

  def test_2398_hdr_ja_bad_vertical_origin_doc(self):
    # vertical text regions have the same origin and extent as all other regions
    self.assertInvalid(
      "src/test/resources/ttml/nbcu/invalid/nbcu053-2398-hdr-ja-bad-vertical-origin.ttml",
      self._CONFIG_2398_HDR,
      "Region 'Region_Vertical_Right': tts:origin SHALL be '5% 15%'"
    )

  def test_2398_hdr_ja_bad_region_origin_doc(self):
    self.assertInvalid(
      "src/test/resources/ttml/nbcu/invalid/nbcu053-2398-hdr-ja-bad-region-origin.ttml",
      self._CONFIG_2398_HDR,
      "Region 'Region_Top': tts:origin SHALL be '5% 15%', found 'None'"
    )

  def test_2398_hdr_ja_bad_region_extent_doc(self):
    # a missing tts:extent is already rejected by the IMSC 1.1 model
    self.assertInvalid(
      "src/test/resources/ttml/nbcu/invalid/nbcu053-2398-hdr-ja-bad-region-extent.ttml",
      self._CONFIG_2398_HDR,
      "Region 'Region_Top': tts:extent SHALL be present"
    )

  def test_2398_hdr_ja_bad_region_extent_value_doc(self):
    self.assertInvalid(
      "src/test/resources/ttml/nbcu/invalid/nbcu053-2398-hdr-ja-bad-region-extent-value.ttml",
      self._CONFIG_2398_HDR,
      "Region 'Region_Top': tts:extent SHALL be '90% 70%'"
    )

  def test_2398_hdr_ja_missing_luminancegain_doc(self):
    self.assertInvalid(
      "src/test/resources/ttml/nbcu/invalid/nbcu053-2398-hdr-ja-missing-luminancegain.ttml",
      self._CONFIG_2398_HDR,
      "In HDR files, tts:luminanceGain SHALL be present"
    )

  def test_25_sdr_bad_luminancegain_doc(self):
    self.assertInvalid(
      "src/test/resources/ttml/nbcu/invalid/nbcu053-25-sdr-bad-luminancegain.ttml",
      self._CONFIG_25_SDR,
      "If present in SDR files, tts:luminanceGain SHALL be present and equal to '1.5'"
    )

  def test_25_sdr_short_duration_doc(self):
    self.assertInvalid(
      "src/test/resources/ttml/nbcu/invalid/nbcu053-25-sdr-short-duration.ttml",
      self._CONFIG_25_SDR,
      "Subtitles SHALL remain on screen for at least"
    )

if __name__ == '__main__':
  unittest.main()

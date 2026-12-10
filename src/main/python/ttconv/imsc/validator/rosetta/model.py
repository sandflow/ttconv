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


'''Validator for [IMSC Rosetta](https://github.com/imsc-rosetta/).
'''

from __future__ import annotations
from dataclasses import dataclass, field
import datetime
import io
import re
import typing

from ttconv.config import ModuleConfiguration
from ttconv.imsc.namespaces import QName
import ttconv.imsc.namespaces as NS
from ttconv.imsc.validator.attribute_vocabulary import AttributeVocabulary, attribute
from ttconv.imsc.validator.event_handler import EventHandler
import ttconv.imsc.validator.imsc11_model as imsc11
import ttconv.imsc.validator.imsc11_validator as imsc11_validator
from ttconv.imsc.validator.imsc11_model import ErrorCountingEventHandler, IMSCElement, IMSCValidationContext
import ttconv.imsc.validator.infoset as IS
import ttconv.imsc.validator.other_attributes as other_attrs
from ttconv.imsc.validator.rosetta.infoset import RosettaInfoset
import ttconv.imsc.validator.rosetta.styles as styles
import ttconv.imsc.validator.style_attributes as style_attrs
from ttconv.imsc.validator.rules import AnyRule, EmptyRule, NodeSequence, OneOrMoreRule, PCDATARule, Rule, SequenceRule, UnorderedRule, ZeroOrMoreRule

ROSETTA = "https://github.com/imsc-rosetta/specification"

FORMAT_NAME = "imsc-rosetta"
# format name of earlier revisions of the specification, which is permitted but deprecated
DEPRECATED_FORMAT_NAME = "rosetta-imsc"
FORMAT_VERSION = "0.0.0"

# maps the namespaces used in a Rosetta document to their mandatory prefix (`None` for the default namespace)
REQUIRED_PREFIXES: typing.Dict[str, typing.Optional[str]] = {
  NS.TTML: None,
  NS.TTM: "ttm",
  NS.TTS: "tts",
  NS.TTP: "ttp",
  NS.XML: "xml",
  NS.EBUTTS: "ebutts",
  NS.ITTS: "itts",
  ROSETTA: "rosetta",
}

# exactly one of these is referenced by a ruby container
RUBY_ALIGN_STYLES = frozenset((styles.SRbAlgnCenter, styles.SRbAlgnAround))
RUBY_STYLES = RUBY_ALIGN_STYLES | {styles.SRbPosnOutside, styles.SRbB, styles.SRbT}

def _style_ids(specs: typing.Iterable[typing.Type[styles.StyleSpecification]]) -> typing.Set[str]:
  return {spec.style_id for spec in specs}

_TIME_RE = re.compile(r"(\d{2}):([0-5]\d):([0-5]\d)\.(\d{3})")

def _parse_time_ms(value: str) -> int:
  '''Parses a time expression in HH:MM:SS.TTT format and returns it in milliseconds'''
  m = _TIME_RE.fullmatch(value)
  if m is None:
    raise ValueError("Time expression `%s` is not in HH:MM:SS.TTT format" % value)
  h, mn, s, ms = (int(g) for g in m.groups())
  return ((h * 60 + mn) * 60 + s) * 1000 + ms

@dataclass
class RosettaValidationContext(IMSCValidationContext):
  # namespace declarations found on the root element
  root_namespaces: typing.Dict[typing.Optional[str], str] = field(default_factory=dict)

@attribute
class BeginAttribute:
  '''begin attribute, restricted to HH:MM:SS.TTT'''
  qname = QName(None, "begin")

  @staticmethod
  def validate(value: str, _ctx):
    _parse_time_ms(value)

@attribute
class EndAttribute:
  '''end attribute, restricted to HH:MM:SS.TTT'''
  qname = QName(None, "end")

  @staticmethod
  def validate(value: str, _ctx):
    _parse_time_ms(value)

@attribute
class CommentAttribute:
  '''rosetta:comment attribute'''
  qname = QName(ROSETTA, "comment")

  @staticmethod
  def validate(_value: str, _ctx):
    pass

class RosettaElement(IMSCElement):
  '''Rosetta elements accept no attributes and no child elements other than those in their content model'''

  non_foreign_namespaces = None

  # styles that the element may reference, or `None` if they are not constrained
  referenceable_styles: typing.Optional[typing.AbstractSet[typing.Type[styles.StyleSpecification]]] = None

  def validate_attributes(self, e: IS.Element, ctx: IMSCValidationContext):
    # namespace prefixes are mandated by the specification
    for name in [e.get_name()] + [a.name for a in e.get_attributes()]:
      if name.qname.ns is None or name.qname.ns == NS.XML:
        continue
      expected = REQUIRED_PREFIXES.get(name.qname.ns)
      if name.qname.ns in REQUIRED_PREFIXES and name.prefix != expected:
        ctx.event_handler.error("Namespace %s must use the prefix `%s` on <%s> (line %s)", name.qname.ns,
          expected or "(default)", e.get_name().qname.local_name, e.get_line_number())
    super().validate_attributes(e, ctx)

    if self.referenceable_styles is not None:
      referenceable_ids = {spec.style_id for spec in self.referenceable_styles}
      for style_id in _get_referenced_style_ids(e):
        if style_id and style_id not in referenceable_ids:
          ctx.event_handler.error("Style `%s` shall not be referenced by <%s> (line %s)", style_id, e.get_name().qname.local_name, e.get_line_number())

def _get_referenced_style_ids(e: IS.Element) -> typing.List[str]:
  sa = e.get_attribute(other_attrs.StyleAttribute.qname)
  return other_attrs.StyleAttribute.parse(sa.value) if sa is not None else []

def _references_style_of_kind(e: IS.Element, kind: typing.Union[type, typing.Tuple[type, ...]]) -> bool:
  '''Returns whether `e` references a style whose specification is an instance of `kind`'''
  return any(isinstance(styles.StyleSpecification.get(style_id), kind) for style_id in _get_referenced_style_ids(e))

class MetadataTextElement(RosettaElement):
  '''A Rosetta metadata element that contains only text, which is unconstrained unless `validate_contents()` is overridden'''
  content_model = PCDATARule()

class Format(MetadataTextElement):
  qname = QName(ROSETTA, "format")

  def validate_contents(self, element: IS.Element, ctx: IMSCValidationContext):
    super().validate_contents(element, ctx)
    text = "".join(c.value for c in element.get_children() if isinstance(c, IS.Text))
    if text == DEPRECATED_FORMAT_NAME:
      ctx.event_handler.warn("rosetta:format `%s` is deprecated, use `%s` instead (line %s)", DEPRECATED_FORMAT_NAME, FORMAT_NAME,
        element.get_line_number())
    elif text != FORMAT_NAME:
      ctx.event_handler.error("rosetta:format shall be `%s` (line %s)", FORMAT_NAME, element.get_line_number())

class Version(MetadataTextElement):
  qname = QName(ROSETTA, "version")

  def validate_contents(self, element: IS.Element, ctx: IMSCValidationContext):
    super().validate_contents(element, ctx)
    text = "".join(c.value for c in element.get_children() if isinstance(c, IS.Text))
    if text != FORMAT_VERSION:
      ctx.event_handler.error("rosetta:version shall be `%s` (line %s)", FORMAT_VERSION, element.get_line_number())

class EnumeratedElement(MetadataTextElement):
  '''An element whose text is one of `values`'''
  values: typing.Tuple[str, ...] = ()

  def validate_contents(self, element: IS.Element, ctx: IMSCValidationContext):
    super().validate_contents(element, ctx)
    text = "".join(c.value for c in element.get_children() if isinstance(c, IS.Text))
    if text not in self.values:
      ctx.event_handler.error("rosetta:%s shall be one of %s (line %s)", self.qname.local_name,
        ", ".join(f"`{v}`" for v in self.values), element.get_line_number())

class Role(EnumeratedElement):
  qname = QName(ROSETTA, "role")
  values = ("SDH", "translationonly", "translationwithforced", "forcedonly")

class OriginalFormat(EnumeratedElement):
  qname = QName(ROSETTA, "originalFormat")
  values = ("EBUSTL", "OpenSTL", "SRT", "FPC", "PAC", "890", "CAP", "SMPTE2052", "EBUTT", "IMSC1.0")

class TimeElement(MetadataTextElement):
  '''An element whose text is a time in HH:MM:SS.TTT format'''

  def validate_contents(self, element: IS.Element, ctx: IMSCValidationContext):
    super().validate_contents(element, ctx)
    text = "".join(c.value for c in element.get_children() if isinstance(c, IS.Text))
    try:
      _parse_time_ms(text)
    except ValueError:
      ctx.event_handler.error("rosetta:%s shall be in HH:MM:SS.TTT format (line %s)", self.qname.local_name, element.get_line_number())

class StartOfProgramme(TimeElement):
  qname = QName(ROSETTA, "startOfProgramme")

class StartOfMedia(TimeElement):
  qname = QName(ROSETTA, "startOfMedia")

# ISO 8601 combined date and time (YYYY-MM-DDThh:mm:ss), with optional fraction
# of a second and optional UTC designator or offset
_ISO8601_RE = re.compile(
  r"(?P<year>\d{4})-(?P<month>\d{2})-(?P<day>\d{2})"
  r"T"
  r"(?P<hour>\d{2})(?::(?P<minute>\d{2})(?::(?P<second>\d{2})(?:[.,]\d+)?)?)?"
  r"(?P<tz>Z|[+-]\d{2}(?::\d{2})?)?"
)

def _is_iso8601_datetime(text: str) -> bool:
  m = _ISO8601_RE.fullmatch(text)
  if m is None:
    return False
  try:
    datetime.date(int(m["year"]), int(m["month"]), int(m["day"]))
  except ValueError:
    return False
  hour, minute, second = int(m["hour"]), int(m["minute"] or 0), int(m["second"] or 0)
  if minute > 59 or second > 60:
    return False
  if hour == 24:
    return minute == 0 and second == 0
  if hour > 23:
    return False
  tz = m["tz"]
  if tz is not None and tz != "Z":
    digits = tz[1:].replace(":", "")
    if int(digits[:2]) > 23 or (len(digits) > 2 and int(digits[2:]) > 59):
      return False
  return True

class DateElement(MetadataTextElement):
  '''An element whose text is an ISO 8601 combined date and time'''

  def validate_contents(self, element: IS.Element, ctx: IMSCValidationContext):
    super().validate_contents(element, ctx)
    text = "".join(c.value for c in element.get_children() if isinstance(c, IS.Text))
    if not _is_iso8601_datetime(text):
      ctx.event_handler.error("rosetta:%s shall be an ISO 8601 combined date and time (line %s)",
        self.qname.local_name, element.get_line_number())

class Created(DateElement):
  qname = QName(ROSETTA, "created")

class Modified(DateElement):
  qname = QName(ROSETTA, "modified")

class Originator(MetadataTextElement):
  qname = QName(ROSETTA, "originator")

class TransformationProduct(MetadataTextElement):
  qname = QName(ROSETTA, "transformationProduct")

class TransformationProductVersion(MetadataTextElement):
  qname = QName(ROSETTA, "transformationProductVersion")

class ForeignElement(imsc11.ForeignElement):
  '''An element in a namespace that is neither a TTML one nor the Rosetta one'''

  def is_instance(self, their_seq: NodeSequence, ctx: IMSCValidationContext) -> bool:
    return super().is_instance(their_seq, ctx) and their_seq.peek().name.qname.ns != ROSETTA

class HeadMetadata(RosettaElement):
  '''`metadata` as a child of `head`. Elements in the Rosetta namespace are constrained by
  https://github.com/imsc-rosetta/imsc-rosetta-specification/blob/main/documents/metadata.md, elements in other
  namespaces are custom metadata, and are not validated. The TTML metadata elements permitted by IMSC 1.1 are also allowed.
  The order of elements is not significant.'''
  qname = QName(NS.TTML, "metadata")
  content_model = UnorderedRule(
    (Format(), 1, 1),
    (Version(), 1, 1),
    (Role(), 0, 1),
    (StartOfProgramme(), 0, 1),
    (StartOfMedia(), 0, 1),
    (Created(), 0, 1),
    (Modified(), 0, 1),
    (Originator(), 0, 1),
    (OriginalFormat(), 0, 1),
    (TransformationProduct(), 0, 1),
    (TransformationProductVersion(), 0, 1),
    (imsc11.Agent(), 0, None),
    (imsc11.Name(), 0, None),
    (imsc11.Actor(), 0, None),
    (imsc11.Copyright(), 0, None),
    (imsc11.Desc(), 0, None),
    (imsc11.Title(), 0, None),
    (imsc11.Item(), 0, None),
    (imsc11.AltText(), 0, None),
    (ForeignElement(), 0, None),
  )

  def validate_contents(self, element: IS.Element, ctx: IMSCValidationContext):
    if self.content_model.match_all(NodeSequence(element.get_children(), non_foreign_ns=self.non_foreign_namespaces), ctx):
      return

    # the content model does not say what is wrong, so look for the usual suspects
    line = element.get_line_number()
    problems: typing.List[typing.Tuple[str, ...]] = []

    rosetta_entries = [(rule, lo, hi) for rule, lo, hi in self.content_model.entries
                       if isinstance(rule, RosettaElement) and rule.qname.ns == ROSETTA]

    known = {rule.qname for rule, _, _ in rosetta_entries}
    for c in element.get_children():
      if isinstance(c, IS.Element) and c.name.qname.ns == ROSETTA and c.name.qname not in known:
        problems.append(("Unknown element <rosetta:%s> in <metadata> (line %s)", c.name.qname.local_name, c.get_line_number()))

    for rule, lo, hi in rosetta_entries:
      count = len(element.get_children_by_qname(rule.qname))
      if count < lo or (hi is not None and count > hi):
        bound = ("exactly", lo) if lo == hi else ("at least", lo) if count < lo else ("at most", hi)
        problems.append(("<metadata> shall contain %s %s <rosetta:%s>, found %s (line %s)",
                         bound[0], "one" if bound[1] == 1 else bound[1], rule.qname.local_name, count, line))

    if not problems:
      problems.append(("%s contents does not match %s (line %s)", self.pattern(), self.content_model.pattern(), line))

    for msg, *args in problems:
      ctx.event_handler.error(msg, *args)

class Style(RosettaElement, imsc11.Style):
  content_model = EmptyRule()
  required_attributes = AttributeVocabulary(other_attrs.XMLIDAttribute)
  optional_attributes = AttributeVocabulary(imsc11.STYLE_ATTRIBUTES, other_attrs.StyleAttribute)

  def validate_attributes(self, e: IS.Element, ctx: IMSCValidationContext):
    super().validate_attributes(e, ctx)

    xml_id = e.get_attribute(other_attrs.XMLIDAttribute.qname)
    if xml_id is None:
      return

    line = e.get_line_number()
    spec = styles.StyleSpecification.get(xml_id.value)
    if spec is None:
      ctx.event_handler.error("Style `%s` is not defined by the specification (line %s)", xml_id.value, line)
      return

    values = {a.name.qname: a.value for a in e.get_attributes() if a.name.qname != other_attrs.XMLIDAttribute.qname}
    spec.validate(values, line, ctx.event_handler)

class Styling(RosettaElement, imsc11.Styling):
  content_model = OneOrMoreRule(Style())
  optional_attributes = AttributeVocabulary()

  def validate_contents(self, element: IS.Element, ctx: IMSCValidationContext):
    super().validate_contents(element, ctx)
    if styles.RQuantisationregion.style_id not in ctx.style_defs:
      ctx.event_handler.error("Style `%s` shall be present (line %s)", styles.RQuantisationregion.style_id, element.get_line_number())

class Region(RosettaElement, imsc11.Region):
  content_model = EmptyRule()
  required_attributes = AttributeVocabulary(
    other_attrs.XMLIDAttribute,
    style_attrs.Origin,
    style_attrs.Extent,
    style_attrs.DisplayAlign,
    other_attrs.StyleAttribute,
  )
  optional_attributes = AttributeVocabulary()

  def validate_attributes(self, e: IS.Element, ctx: IMSCValidationContext):
    super().validate_attributes(e, ctx)
    if e.has_attribute(other_attrs.StyleAttribute.qname) and \
        set(_get_referenced_style_ids(e)) not in ({styles.RDefault.style_id}, {styles.RDefault.style_id, styles.RVertical.style_id}):
      ctx.event_handler.error("style on <region> shall be `r_default` or `r_default r_vertical` (line %s)", e.get_line_number())

class Layout(RosettaElement, imsc11.Layout):
  content_model = OneOrMoreRule(Region())
  optional_attributes = AttributeVocabulary()

class Head(RosettaElement, imsc11.Head):
  content_model = SequenceRule(HeadMetadata(), Styling(), Layout())
  optional_attributes = AttributeVocabulary()

class Br(RosettaElement):
  qname = QName(NS.TTML, "br")
  content_model = EmptyRule()

class TextSpan(RosettaElement):
  '''A `span` that contains only text'''
  qname = imsc11.Span.qname
  content_model = PCDATARule()
  optional_attributes = AttributeVocabulary(other_attrs.StyleAttribute)
  applicable_styles = imsc11.Span.applicable_styles
  referenceable_styles = frozenset((
    styles.SFgBlack, styles.SFgRed, styles.SFgYellow, styles.SFgGreen,
    styles.SFgCyan, styles.SFgBlue, styles.SFgMagenta, styles.SFgWhite,
    styles.SOutlineBlack, styles.SOutlineRed, styles.SOutlineYellow, styles.SOutlineGreen,
    styles.SOutlineCyan, styles.SOutlineBlue, styles.SOutlineMagenta, styles.SOutlineWhite,
    styles.SDropBlack, styles.SDropRed, styles.SDropYellow, styles.SDropGreen,
    styles.SDropCyan, styles.SDropBlue, styles.SDropMagenta, styles.SDropWhite,
    styles.SNoneBlack, styles.SNoneRed, styles.SNoneYellow, styles.SNoneGreen,
    styles.SNoneCyan, styles.SNoneBlue, styles.SNoneMagenta, styles.SNoneWhite,
    styles.PsBgBoxedBlack, styles.PsBgBoxedRed, styles.PsBgBoxedYellow, styles.PsBgBoxedGreen,
    styles.PsBgBoxedCyan, styles.PsBgBoxedBlue, styles.PsBgBoxedMagenta, styles.PsBgBoxedWhite,
    styles.PsBgGhostBoxedBlack, styles.PsBgGhostBoxedRed, styles.PsBgGhostBoxedYellow, styles.PsBgGhostBoxedGreen,
    styles.PsBgGhostBoxedCyan, styles.PsBgGhostBoxedBlue, styles.PsBgGhostBoxedMagenta, styles.PsBgGhostBoxedWhite,
    styles.SItalic, styles.SBold, styles.SUnderline, styles.SCombine,
    styles.SRbB, styles.SRbT, styles.SRbAlgnCenter, styles.SRbAlgnAround, styles.SRbPosnOutside,
    styles.SEmfFco, styles.SEmfFdo, styles.SEmfFso, styles.SEmfOco, styles.SEmfOdo, styles.SEmfOso,
  ))

  def validate_contents(self, element: IS.Element, ctx: IMSCValidationContext):
    super().validate_contents(element, ctx)
    if not _style_ids(RUBY_STYLES).isdisjoint(_get_referenced_style_ids(element)):
      ctx.event_handler.error("Ruby styles shall only be used on <span> elements that contain ruby (line %s)", element.get_line_number())

class BrOnlySpan(RosettaElement):
  '''A `span` that contains a single `br`, and has no attributes'''
  qname = imsc11.Span.qname
  content_model = Br()
  optional_attributes = AttributeVocabulary()

  def is_instance(self, their_seq: NodeSequence, ctx: IMSCValidationContext) -> bool:
    return super().is_instance(their_seq, ctx) and len(their_seq.peek().get_children_by_qname(Br.qname)) > 0

class RubyPart(RosettaElement):
  '''A `span` that contains only text, and references `style`. Either the base or the text of a ruby container.'''
  qname = imsc11.Span.qname
  content_model = PCDATARule()
  required_attributes = AttributeVocabulary(other_attrs.StyleAttribute)
  applicable_styles = imsc11.Span.applicable_styles
  style: typing.Type[styles.StyleSpecification]
  referenceable_styles = TextSpan.referenceable_styles

  def is_instance(self, their_seq: NodeSequence, ctx: IMSCValidationContext) -> bool:
    return super().is_instance(their_seq, ctx) and self.style.style_id in _get_referenced_style_ids(their_seq.peek())

  def pattern(self):
    return f"{self.qname.local_name}[{self.style.style_id}]"

class RubyBase(RubyPart):
  '''A `span` that contains the base of a ruby container'''
  style = styles.SRbB

class RubyText(RubyPart):
  '''A `span` that contains the text of a ruby container'''
  style = styles.SRbT

class RubySpan(RosettaElement):
  '''A `span` that references exactly one of `RUBY_ALIGN_STYLES`, and contains a ruby base and a ruby text, in any order'''
  qname = imsc11.Span.qname
  content_model = UnorderedRule((RubyBase(), 1, 1), (RubyText(), 1, 1))
  required_attributes = AttributeVocabulary(other_attrs.StyleAttribute)
  referenceable_styles = TextSpan.referenceable_styles
  applicable_styles = AttributeVocabulary(
    imsc11.Span.applicable_styles,
    style_attrs.RubyAlign,
    style_attrs.RubyPosition,
  )

  def is_instance(self, their_seq: NodeSequence, ctx: IMSCValidationContext) -> bool:
    return super().is_instance(their_seq, ctx) and \
      len(_style_ids(RUBY_ALIGN_STYLES).intersection(_get_referenced_style_ids(their_seq.peek()))) == 1

class P(RosettaElement):
  qname = QName(NS.TTML, "p")
  required_attributes = AttributeVocabulary(other_attrs.StyleAttribute)
  applicable_styles = imsc11.P.applicable_styles
  referenceable_styles = frozenset((
    styles.PFont1, styles.PFont2,
    styles.PRtl,
    styles.PAlStart, styles.PAlEnd, styles.PAlCenter,
    styles.PAlStartCenter, styles.PAlStartEnd,
    styles.PAlEndStart, styles.PAlEndCenter,
    styles.PAlCenterStart, styles.PAlCenterEnd,
    styles.PRbResOutside, styles.PShear,
    styles.PsBgBoxedBlack, styles.PsBgBoxedRed, styles.PsBgBoxedYellow, styles.PsBgBoxedGreen,
    styles.PsBgBoxedCyan, styles.PsBgBoxedBlue, styles.PsBgBoxedMagenta, styles.PsBgBoxedWhite,
    styles.PsBgGhostBoxedBlack, styles.PsBgGhostBoxedRed, styles.PsBgGhostBoxedYellow, styles.PsBgGhostBoxedGreen,
    styles.PsBgGhostBoxedCyan, styles.PsBgGhostBoxedBlue, styles.PsBgGhostBoxedMagenta, styles.PsBgGhostBoxedWhite,
  ))
  content_model = ZeroOrMoreRule(AnyRule(BrOnlySpan(), RubySpan(), TextSpan()))

  def validate_attributes(self, e: IS.Element, ctx: IMSCValidationContext):
    super().validate_attributes(e, ctx)
    if e.has_attribute(other_attrs.StyleAttribute.qname) and not {styles.PFont1.style_id, styles.PFont2.style_id} & set(_get_referenced_style_ids(e)):
      ctx.event_handler.error("style on <p> shall contain p_font1 or p_font2 (line %s)", e.get_line_number())

  def validate_contents(self, element: IS.Element, ctx: IMSCValidationContext):
    # whitespace is significant since xml:space is preserve and mixed_content is `False`
    if any(isinstance(c, IS.Text) for c in element.get_children()):
      ctx.event_handler.error("<p> shall not contain text or whitespace outside of <span> (line %s)", element.get_line_number())
    super().validate_contents(element, ctx)

class DivMetadata(RosettaElement):
  '''`metadata` as a child of `div`'''
  qname = QName(NS.TTML, "metadata")
  content_model = EmptyRule()
  required_attributes = AttributeVocabulary(CommentAttribute)

class Div(RosettaElement):
  qname = QName(NS.TTML, "div")
  referenceable_styles = frozenset((
    styles.DDefault, styles.DFillgap, styles.DForced, styles.DOutline, styles.DDrop, styles.DNone,
  ))
  required_attributes = AttributeVocabulary(
    other_attrs.XMLIDAttribute,
    other_attrs.RegionAttribute,
    BeginAttribute,
    EndAttribute,
    other_attrs.StyleAttribute,
  )
  applicable_styles = imsc11.Div.applicable_styles
  content_model = ZeroOrMoreRule(AnyRule(DivMetadata(), P()))

  def validate_attributes(self, e: IS.Element, ctx: IMSCValidationContext):
    super().validate_attributes(e, ctx)
    line = e.get_line_number()

    xml_id = e.get_attribute(other_attrs.XMLIDAttribute.qname)
    if xml_id is not None and not xml_id.value.startswith("e_"):
      ctx.event_handler.error("xml:id of <div> shall start with `e_` (line %s)", line)

    if e.has_attribute(other_attrs.StyleAttribute.qname) and styles.DDefault.style_id not in _get_referenced_style_ids(e):
      ctx.event_handler.error("style on <div> shall contain d_default (line %s)", line)

    begin = e.get_attribute(BeginAttribute.qname)
    end = e.get_attribute(EndAttribute.qname)
    if begin is not None and end is not None:
      try:
        if _parse_time_ms(begin.value) >= _parse_time_ms(end.value):
          ctx.event_handler.error("begin shall precede end on <div> (line %s)", line)
      except ValueError:
        pass # already reported when validating each attribute

  def validate_contents(self, element: IS.Element, ctx: IMSCValidationContext):
    super().validate_contents(element, ctx)
    line = element.get_line_number()

    # s_outlinexxx, s_dropxxx and s_nonexxx require d_outline, d_drop and d_none, respectively, to be referenced directly by
    # the `style` of the `div` or of `_d_default`, and outline and dropshadow cannot be mixed
    in_effect = set(_get_referenced_style_ids(element))
    d_default = ctx.style_defs.get(styles.BaseDDefault.style_id)
    if d_default is not None:
      in_effect |= d_default.style_refs
    used = set()
    for span in (e for e in element.dfs_iterator() if e.name.qname == imsc11.Span.qname):
      for style_id in _get_referenced_style_ids(span):
        spec = styles.StyleSpecification.get(style_id)
        if spec is None or spec.required_div_style is None:
          continue
        required = spec.required_div_style.style_id
        used.add(required)
        if required not in in_effect:
          ctx.event_handler.error("Style `%s` shall not be used on <span> unless `%s` is specified in `_d_default` or on <div> (line %s)",
            style_id, required, span.get_line_number())
    if {styles.DOutline.style_id, styles.DDrop.style_id} <= used:
      ctx.event_handler.error("Outline and dropshadow styles shall not be mixed in a <div> (line %s)", line)

    # boxing (ps_bg_xxx on every base level <span>) and striping (ps_bg_xxx on every <p>) are applied consistently
    paragraphs = element.get_children_by_qname(P.qname)

    # whether an element of the <div> references a ps_bg_boxedxxx style
    boxed = False
    # whether an element of the <div> references a ps_bg_ghostboxedxxx style
    ghost = False
    # whether a <p> references a ps_bg_xxx style
    boxed_p = False
    # whether a <p> references no ps_bg_xxx style
    unboxed_p = False
    # whether a base level <span> references a ps_bg_xxx style
    boxed_span = False
    # whether a base level <span> references no ps_bg_xxx style, and neither does its <p>
    unboxed_span = False
    for p in paragraphs:
      p_has_boxing = _references_style_of_kind(p, (styles.BoxedBackgroundSpecification, styles.GhostBoxedBackgroundSpecification))
      boxed_p = boxed_p or p_has_boxing
      unboxed_p = unboxed_p or not p_has_boxing
      for e in p.dfs_iterator():
        e_boxed = _references_style_of_kind(e, styles.BoxedBackgroundSpecification)
        e_ghost = _references_style_of_kind(e, styles.GhostBoxedBackgroundSpecification)
        boxed = boxed or e_boxed
        ghost = ghost or e_ghost
        # base level <span> elements are the children of <p> that do not contain <br>
        if e.parent is p and e.name.qname == imsc11.Span.qname and not e.get_children_by_qname(Br.qname):
          if e_boxed or e_ghost:
            boxed_span = True
          elif not p_has_boxing:
            unboxed_span = True

    if boxed and ghost:
      ctx.event_handler.error("ps_bg_boxedxxx and ps_bg_ghostboxedxxx styles shall not be mixed in a <div> (line %s)", line)

    if boxed_p and unboxed_p:
      ctx.event_handler.error("A ps_bg_xxx style shall be applied to every <p> of a <div> if it is applied to one (line %s)", line)

    if boxed_span and unboxed_span:
      ctx.event_handler.error("A ps_bg_xxx style shall be applied to every base level <span> of a <div> if it is applied to one (line %s)", line)

class Body(RosettaElement):
  qname = QName(NS.TTML, "body")
  content_model = OneOrMoreRule(Div())

class TT(RosettaElement, imsc11.TT):
  content_model = SequenceRule(Head(), Body())
  required_attributes = AttributeVocabulary(
    other_attrs.TimeBaseAttribute,
    other_attrs.CellResolutionAttribute,
    other_attrs.XMLSpaceAttribute,
    other_attrs.FrameRateAttribute,
    other_attrs.FrameRateMultiplierAttribute,
    other_attrs.XMLLangAttribute,
  )
  optional_attributes = AttributeVocabulary()

  def validate_attributes(self, e: IS.Element, ctx: IMSCValidationContext):
    super().validate_attributes(e, ctx)
    line = e.get_line_number()

    time_base = e.get_attribute(other_attrs.TimeBaseAttribute.qname)
    if time_base is not None and time_base.value != "media":
      ctx.event_handler.error("timeBase on <tt> shall be `media` (line %s)", line)

    cell_resolution = e.get_attribute(other_attrs.CellResolutionAttribute.qname)
    if cell_resolution is not None and cell_resolution.value != "30 15":
      ctx.event_handler.error("cellResolution on <tt> shall be `30 15` (line %s)", line)

    xml_space = e.get_attribute(other_attrs.XMLSpaceAttribute.qname)
    if xml_space is not None and xml_space.value != "preserve":
      ctx.event_handler.error("space on <tt> shall be `preserve` (line %s)", line)

    assert isinstance(ctx, RosettaValidationContext)
    for uri, prefix in REQUIRED_PREFIXES.items():
      if ctx.root_namespaces.get(prefix) != uri:
        ctx.event_handler.error("<tt> shall declare %s (line %s)",
          f"xmlns:{prefix}=\"{uri}\"" if prefix else f"xmlns=\"{uri}\"", line)

  def validate_contents(self, element: IS.Element, ctx: IMSCValidationContext):
    super().validate_contents(element, ctx)

    # so that subtitles do not move depending on whether ruby is present, every
    # <p> of a document that uses ruby should reference p_rb_res_outside
    elements = list(element.dfs_iterator())
    if any(e.name.qname == imsc11.Span.qname and len(_style_ids(RUBY_ALIGN_STYLES).intersection(_get_referenced_style_ids(e))) == 1 for e in elements):
      for p in (e for e in elements if e.name.qname == P.qname):
        if styles.PRbResOutside.style_id not in _get_referenced_style_ids(p):
          ctx.event_handler.warn("style on <p> should contain p_rb_res_outside since the document contains ruby (line %s)", p.get_line_number())

def validate(
  f: typing.BinaryIO,
  config: typing.Optional[ModuleConfiguration] = None, # pylint: disable=unused-argument
  event_handler: typing.Optional[EventHandler] = None,
  progress_callback: typing.Callable[[float], None] = lambda _: None
) -> bool:
  '''Validates `f` and returns whether no ERROR-or-above records were logged.

  `f` must be a valid IMSC 1.1 document, and validation stops at the first failure of the IMSC 1.1 model.

  `progress_callback` is called with the fraction, between 0 and 1, of the validation that is completed.'''
  xml_doc = f.read()

  # IMSC 1.1 validation
  if not imsc11_validator.validate(io.BytesIO(xml_doc), event_handler=event_handler, progress_callback=progress_callback):
    return False

  # IMSC Rosetta constraints
  counting_handler = ErrorCountingEventHandler(event_handler)

  infoset = RosettaInfoset.fromFile(io.BytesIO(xml_doc), counting_handler)
  if infoset is None:
    return False

  if infoset.xml_declaration is None:
    counting_handler.error("The XML declaration is missing")
  else:
    version, encoding, standalone = infoset.xml_declaration
    if version != "1.0":
      counting_handler.error("XML declaration version shall be `1.0`, not `%s`", version)
    if encoding is None or encoding.upper() != "UTF-8":
      counting_handler.error("XML declaration encoding shall be `UTF-8`, not `%s`", encoding)
    if standalone != 1:
      counting_handler.error("XML declaration standalone shall be `yes`")

  ctx = RosettaValidationContext(
    namespaces=infoset.namespaces,
    root_namespaces=infoset.root_namespaces,
    event_handler=counting_handler
  )

  if not TT().match(NodeSequence([infoset.root]), ctx):
    ctx.event_handler.error("Root element must be tt")

  return counting_handler.error_count == 0

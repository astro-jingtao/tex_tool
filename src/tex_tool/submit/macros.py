"""Detect (and optionally strip) unused macro definitions in flattened LaTeX.

A macro counts as used when its control sequence occurs anywhere in the
document outside the definition's own span — including inside other macro
definitions, whose expansion may reach it. That rule is conservative: a
macro referenced only by other never-used macros is still reported as used.
Dynamic names built with ``\\csname`` cannot be traced, so their presence
disables stripping entirely (detection still runs).
"""

from dataclasses import dataclass, field
import re
from typing import Optional

# \newcommand-family heads (starred variants included).
_DEF_FAMILY = re.compile(r"\\(?:newcommand|renewcommand|providecommand|DeclareRobustCommand)\*?\s*")
# \def\name — TeX primitive definition.
_DEF_PRIMITIVE = re.compile(r"\\def\s*\\([A-Za-z@]+)")
_NEWCOMMAND_NAME = re.compile(r"\s*(?:\{\\([A-Za-z@]+)\}|\\([A-Za-z@]+))")
_OPTIONAL_ARG = re.compile(r"\s*\[\s*\d+\s*\]")


@dataclass
class MacroDefinition:
    """One definition site: the macro name and its full character span."""

    name: str
    start: int
    end: int


@dataclass
class UnusedReport:
    """Outcome of scanning a document for unused macro definitions."""

    unused: list[str] = field(default_factory=list)
    unparsed_heads: int = 0
    csname_present: bool = False

    @property
    def stripping_allowed(self) -> bool:
        """False when dynamic names (\\csname) make static tracing unsafe."""
        return not self.csname_present


def _matching_brace(text: str, open_idx: int) -> Optional[int]:
    """Index of the brace closing the one at *open_idx*, or None."""
    depth = 0
    i = open_idx
    while i < len(text):
        ch = text[i]
        if ch == "\\":
            i += 2
            continue
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return i
        i += 1
    return None


def _skip_ws(text: str, i: int) -> int:
    while i < len(text) and text[i] in " \t\r\n":
        i += 1
    return i


def _family_span(text: str, head_end: int) -> Optional[tuple[str, int]]:
    """Parse one \\newcommand-family definition after its head; name + span end."""
    name_match = _NEWCOMMAND_NAME.match(text, head_end)
    if name_match is None:
        return None
    name = name_match.group(1) or name_match.group(2)
    i = _skip_ws(text, name_match.end())
    # Optional [n-args] and [default] arguments precede the body.
    arg_count = _OPTIONAL_ARG.match(text, i)
    if arg_count is not None:
        i = _skip_ws(text, arg_count.end())
        if i < len(text) and text[i] == "[":
            close = text.find("]", i)
            if close == -1:
                return None
            i = _skip_ws(text, close + 1)
    if i >= len(text) or text[i] != "{":
        return None
    body_end = _matching_brace(text, i)
    if body_end is None:
        return None
    return name, body_end + 1


def _primitive_span(text: str, name_end: int) -> Optional[int]:
    """Span end of one \\def definition: parameter text up to the body braces."""
    i = _skip_ws(text, name_end)
    # Parameter text (#1, #2, delimiters) runs until the body's first brace.
    while i < len(text) and text[i] != "{":
        if text[i] == "\\":
            i += 2
            continue
        i += 1
    if i >= len(text):
        return None
    body_end = _matching_brace(text, i)
    if body_end is None:
        return None
    return body_end + 1


def find_definitions(text: str) -> tuple[list[MacroDefinition], int]:
    """Locate every parseable macro definition; count heads left unparsed."""
    definitions: list[MacroDefinition] = []
    unparsed = 0
    for match in _DEF_FAMILY.finditer(text):
        parsed = _family_span(text, match.end())
        if parsed is None:
            unparsed += 1
            continue
        name, end = parsed
        definitions.append(MacroDefinition(name, match.start(), end))
    for match in _DEF_PRIMITIVE.finditer(text):
        end = _primitive_span(text, match.end())
        if end is None:
            unparsed += 1
            continue
        definitions.append(MacroDefinition(match.group(1), match.start(), end))
    return definitions, unparsed


def scan_unused(text: str) -> UnusedReport:
    """Report macro names with no use outside their own definitions.

    An occurrence inside *another* macro's definition counts as a use —
    that definition may itself expand into this one.
    """
    report = UnusedReport(csname_present="\\csname" in text)
    definitions, unparsed = find_definitions(text)
    report.unparsed_heads = unparsed
    for name in {d.name for d in definitions}:
        own_spans = [(d.start, d.end) for d in definitions if d.name == name]
        pattern = re.compile(r"\\" + re.escape(name) + r"(?![A-Za-z@])")
        used = any(
            not any(s <= match.start() and match.end() <= e for s, e in own_spans)
            for match in pattern.finditer(text)
        )
        if not used:
            report.unused.append(name)
    report.unused.sort()
    return report


def strip_unused(text: str, names: list[str]) -> str:
    """Remove every definition of *names*; spans are cut back-to-front."""
    wanted = set(names)
    definitions, _ = find_definitions(text)
    targets = sorted(((d.start, d.end) for d in definitions if d.name in wanted), reverse=True)
    for start, end in targets:
        text = text[:start] + text[end:]
    return text

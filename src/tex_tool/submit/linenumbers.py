"""Detect and strip line-number mechanisms (lineno) in a LaTeX document.

arXiv wants a clean reading copy without line numbers; AAS journal review
wants them on. Line numbers can be activated through three mechanisms: the
AASTeX ``linenumbers`` class option, loading the ``lineno`` package, and the
``\\linenumbers`` command. This module detects all three and strips them.
"""

from dataclasses import dataclass
import re

AASTEX_CLASS = re.compile(r"aastex\d*|emulateapj")

_DOCUMENTCLASS = re.compile(r"\\documentclass(?:\[(?P<opts>[^\]]*)\])?\s*\{(?P<cls>[^}]+)\}")
_PACKAGE_LINE = re.compile(
    r"^([ \t]*\\usepackage)(\[[^\]]*\])?\{(?P<pkgs>[^}]*)\}[ \t]*$", re.MULTILINE
)
_LINENUMBERS_CMD = re.compile(r"\\linenumbers(?![A-Za-z])(?:\[[^\]]*\])?")


@dataclass
class LinenumberState:
    """Which line-number mechanisms a document contains."""

    document_class: str
    aastex: bool
    class_option: bool
    package: bool
    command: bool

    @property
    def active(self) -> bool:
        """Whether line numbers actually render (command, or AASTeX option)."""
        return self.command or (self.aastex and self.class_option)


def read_state(text: str) -> LinenumberState:
    """Scan *text* for the class and every line-number mechanism."""
    match = _DOCUMENTCLASS.search(text)
    cls = match.group("cls").strip() if match else ""
    options = (match.groupdict().get("opts") or "") if match else ""
    return LinenumberState(
        document_class=cls,
        aastex=bool(cls) and bool(AASTEX_CLASS.fullmatch(cls)),
        class_option=bool(match) and "linenumbers" in [o.strip() for o in options.split(",")],
        package=any(
            "lineno" in [p.strip() for p in m.group("pkgs").split(",")]
            for m in _PACKAGE_LINE.finditer(text)
        ),
        command=bool(_LINENUMBERS_CMD.search(text)),
    )


def strip_linenos(text: str) -> tuple[str, list[str]]:
    """Remove every line-number mechanism from *text*.

    Returns the new text and a description of each removal. The AASTeX
    ``linenumbers`` class option is dropped from the option list (other
    options survive); the ``lineno`` package is removed from its
    ``\\usepackage`` (the whole line when it was the only package);
    ``\\linenumbers`` tokens are cut out and lines left empty by the cut
    are removed.
    """
    removals: list[str] = []

    def drop_option(match: re.Match) -> str:
        options = [o.strip() for o in (match.groupdict().get("opts") or "").split(",")]
        if "linenumbers" not in options:
            return match.group(0)
        removals.append("removed 'linenumbers' class option")
        kept = [o for o in options if o and o != "linenumbers"]
        if kept:
            return rf"\documentclass[{','.join(kept)}]{{{match.group('cls')}}}"
        return rf"\documentclass{{{match.group('cls')}}}"

    text = _DOCUMENTCLASS.sub(drop_option, text)

    kept_lines: list[str] = []
    for source_line in text.splitlines(keepends=True):
        package_match = _PACKAGE_LINE.match(source_line.rstrip("\r\n"))
        if package_match and "lineno" in [
            p.strip() for p in package_match.group("pkgs").split(",")
        ]:
            rest = [
                p.strip() for p in package_match.group("pkgs").split(",") if p.strip() != "lineno"
            ]
            if rest:
                removals.append("removed 'lineno' from \\usepackage list")
                options = package_match.group(2) or ""
                kept_lines.append(f"{package_match.group(1)}{options}{{{','.join(rest)}}}\n")
            else:
                removals.append("removed \\usepackage{lineno}")
            continue

        line = source_line
        stripped = _LINENUMBERS_CMD.sub("", line)
        if stripped != line:
            removals.append("removed \\linenumbers command")
            line = stripped if stripped.strip() else ""
        if line:
            kept_lines.append(line)
    return "".join(kept_lines), removals

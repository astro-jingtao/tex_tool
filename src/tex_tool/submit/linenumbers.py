"""Detect line-number mechanisms (lineno) in a LaTeX document.

arXiv wants a clean reading copy without line numbers; AAS journal review
wants them on. Line numbers can be activated through three mechanisms: the
AASTeX ``linenumbers`` class option, loading the ``lineno`` package, and the
``\\linenumbers`` command. This module detects all three; ``submit`` checks
the policy and refuses a non-conforming document — it never edits line
numbers automatically.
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

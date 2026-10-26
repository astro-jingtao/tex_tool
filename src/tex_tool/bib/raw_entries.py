"""Locate BibTeX entries in raw file text without re-serializing.

:func:`tex_tool.bib.merge_bib.parse_entries` gives field data but loses the
original formatting; this module yields the character spans of each
``@type{key, ...}`` block so commands can edit the raw text surgically
(removing entries, patching keys) while every other byte stays untouched.
"""

from collections.abc import Iterator
from dataclasses import dataclass
import re

# An entry head must start a line (leading blanks allowed): a '@' inside a
# field value mid-line must not be mistaken for a new entry. Both brace- and
# paren-delimited entries are accepted.
ENTRY_HEAD = re.compile(r"^[ \t]*@\s*([A-Za-z]+)\s*([({])", re.MULTILINE)

# Block-level types that are not citation entries; their spans are skipped.
NON_ENTRY_TYPES = frozenset({"comment", "string", "preamble"})


@dataclass
class RawEntry:
    """One ``@type{key, ...}`` block and its span in the file text."""

    key: str
    entry_type: str
    start: int  # index of the '@'
    end: int  # index just past the closing delimiter
    key_start: int  # index of the first key character in the head
    key_end: int  # index just past the last key character


def _find_block_end(text: str, open_idx: int, delimiter: str) -> int:
    """Return the index just past the delimiter closing the block at *open_idx*.

    Braces nest; inside a paren-delimited block, parentheses count only
    outside braces (BibTeX respects braces there).
    """
    depth = 0
    brace_depth = 0
    for idx in range(open_idx, len(text)):
        char = text[idx]
        if char == "{":
            brace_depth += 1
            if delimiter == "{":
                depth += 1
        elif char == "}":
            if delimiter == "{":
                depth -= 1
            brace_depth -= 1
        elif delimiter == "(" and brace_depth == 0:
            if char == "(":
                depth += 1
            elif char == ")":
                depth -= 1
        if depth == 0 and brace_depth == 0:
            return idx + 1
    raise ValueError(f"unclosed BibTeX block starting at index {open_idx}")


def _parse_key(text: str, body_start: int, block_end: int) -> tuple[int, int]:
    """Return ``(key_start, key_end)`` for the key inside one entry head.

    The key runs from the first non-space character after the opening
    delimiter up to the comma that closes the head.
    """
    idx = body_start
    while idx < block_end and text[idx].isspace():
        idx += 1
    key_start = idx
    while idx < block_end and text[idx] != ",":
        idx += 1
    if idx >= block_end:
        raise ValueError(f"missing ',' after entry key at index {key_start}")
    key_end = idx
    while key_end > key_start and text[key_end - 1].isspace():
        key_end -= 1
    return key_start, key_end


def iter_raw_entries(text: str) -> Iterator[RawEntry]:
    """Yield each citation entry in *text* in file order with its span.

    ``@string`` / ``@preamble`` / ``@comment`` blocks are skipped. Text
    between entries (comments, blank lines) is not reported; callers keep it
    by editing only inside the yielded spans.
    """
    pos = 0
    while True:
        match = ENTRY_HEAD.search(text, pos)
        if match is None:
            return
        entry_type = match.group(1)
        open_idx = match.end() - 1
        delimiter = match.group(2)
        block_end = _find_block_end(text, open_idx, delimiter)
        if entry_type.lower() in NON_ENTRY_TYPES:
            pos = block_end
            continue
        key_start, key_end = _parse_key(text, open_idx + 1, block_end)
        yield RawEntry(
            key=text[key_start:key_end],
            entry_type=entry_type,
            start=match.start(),
            end=block_end,
            key_start=key_start,
            key_end=key_end,
        )
        pos = block_end

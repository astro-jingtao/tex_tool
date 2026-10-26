"""Remove entries that duplicate an earlier entry's DOI, in place.

Unlike ``bib merge`` (which re-serializes a whole folder into a new file),
this command edits one ``.bib`` file surgically: only the removed entries'
text blocks are deleted, so the formatting and comments of everything else
are preserved byte for byte.
"""

import argparse
from pathlib import Path

from tex_tool.bib.merge_bib import parse_entries
from tex_tool.bib.raw_entries import iter_raw_entries

# URL / scheme prefixes commonly prepended to DOIs in exported records.
DOI_PREFIXES = (
    "https://doi.org/",
    "http://doi.org/",
    "https://dx.doi.org/",
    "http://dx.doi.org/",
    "doi:",
    "DOI:",
)


def normalize_doi(doi: str) -> str:
    """Normalize *doi* for comparison: lowercase, no prefix, no whitespace."""
    value = doi.strip().lower()
    changed = True
    while changed:
        changed = False
        for prefix in DOI_PREFIXES:
            lower_prefix = prefix.lower()
            if value.startswith(lower_prefix):
                value = value[len(lower_prefix) :]
                changed = True
    return value


def plan_doi_removals(entries: list[dict[str, str]]) -> dict[str, str]:
    """Map each duplicate entry key to the key it duplicates (kept entry).

    The first entry carrying a DOI survives; every later entry with the same
    normalized DOI is scheduled for removal. Entries without a DOI are never
    removed.
    """
    keeper: dict[str, str] = {}
    removals: dict[str, str] = {}
    for entry in entries:
        doi = entry.get("doi")
        if not doi:
            continue
        normalized = normalize_doi(doi)
        if normalized in keeper:
            removals[entry["ID"]] = keeper[normalized]
        else:
            keeper[normalized] = entry["ID"]
    return removals


def _remove_entries(text: str, keys: set[str]) -> str:
    """Delete the raw blocks of *keys* from *text*, preserving everything else.

    Each removed entry takes the whitespace separating it from the next
    block with it, so the survivor before it keeps its own separator and the
    blank-line style of the file is preserved; comments are never touched.
    """
    raw_entries = list(iter_raw_entries(text))
    spans = {raw.key: raw for raw in raw_entries}
    missing = sorted(keys - spans.keys())
    if missing:
        raise ValueError(f"entry key(s) not found in raw text: {', '.join(missing)}")
    if len(spans) != len(raw_entries):
        raise ValueError("duplicate entry keys in raw text; fix the file first")

    pieces: list[str] = []
    pos = 0
    for raw in raw_entries:
        if raw.key not in keys:
            continue
        pieces.append(text[pos : raw.start])
        pos = raw.end
        while pos < len(text) and text[pos].isspace():
            pos += 1
    pieces.append(text[pos:])
    return "".join(pieces)


def dedupe_file(bib_file: str, dry_run: bool = False) -> list[tuple[str, str, str]]:
    """Remove same-DOI duplicates from *bib_file*.

    Returns one ``(removed_key, kept_key, doi)`` triple per removed entry.
    With *dry_run* the plan is computed but the file is left untouched.
    """
    text = Path(bib_file).read_text(encoding="utf-8")
    entries = parse_entries(text)
    raw_entries = list(iter_raw_entries(text))
    if len(entries) != len(raw_entries):
        raise ValueError(
            f"parser found {len(entries)} entries but raw scan found {len(raw_entries)}; "
            "refusing to edit"
        )
    doi_by_key = {entry["ID"]: entry.get("doi", "") for entry in entries}
    removals = plan_doi_removals(entries)
    if removals and not dry_run:
        Path(bib_file).write_text(_remove_entries(text, set(removals.keys())), encoding="utf-8")
    return [(removed, kept, doi_by_key[removed]) for removed, kept in removals.items()]


COMMAND = "dedupe"
COMMAND_HELP = "Remove entries with a duplicate DOI from one .bib file in place"


def add_subparser(subparsers: argparse._SubParsersAction) -> None:
    """Register the ``dedupe`` subcommand on *subparsers*."""
    parser = subparsers.add_parser(COMMAND, help=COMMAND_HELP)
    parser.add_argument("bib_file", help=".bib file to edit in place")
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="only print what would be removed; write nothing",
    )
    parser.set_defaults(func=run)


def run(args: argparse.Namespace) -> None:
    """Handle ``bib dedupe``: remove later same-DOI entries from the file."""
    removed = dedupe_file(args.bib_file, dry_run=args.dry_run)
    if not removed:
        print(f"No duplicate-DOI entries in {args.bib_file}.")
        return
    verb = "Would remove" if args.dry_run else "Removed"
    for removed_key, kept_key, doi in removed:
        print(f"{verb} {removed_key} (duplicate of {kept_key}, doi: {doi})")
    print(f"{verb} {len(removed)} entr{'y' if len(removed) == 1 else 'ies'}.")

"""Rename every entry key to ``{FirstAuthorLast}{Year}_{Keywords}`` in place.

The key convention: the first author's last name (braces stripped, LaTeX
accents folded to ASCII, collaboration words dropped), the four-digit year,
an underscore, then the first significant title words in PascalCase. Only
the ``@type{key,`` heads are patched — every other byte of the file is
untouched. Keys already matching the convention are left as they are, so
the command is idempotent.
"""

import argparse
from pathlib import Path
import re
import string
import unicodedata

from tex_tool.bib.merge_bib import parse_entries
from tex_tool.bib.raw_entries import iter_raw_entries

DEFAULT_KEYWORD_WORDS = 3

# Words never used as keywords: function words plus publication-phrase filler.
STOPWORDS = frozenset(
    {
        "a",
        "an",
        "the",
        "and",
        "or",
        "of",
        "in",
        "on",
        "for",
        "to",
        "from",
        "with",
        "without",
        "by",
        "at",
        "as",
        "is",
        "are",
        "be",
        "been",
        "was",
        "were",
        "its",
        "their",
        "into",
        "onto",
        "over",
        "under",
        "between",
        "among",
        "during",
        "toward",
        "towards",
        "near",
        "via",
        "using",
        "use",
        "used",
        "versus",
        "vs",
    }
)

# Series numbers ("Paper III") carry no identifying content.
ROMAN_NUMERALS = frozenset(
    {"i", "ii", "iii", "iv", "v", "vi", "vii", "viii", "ix", "x", "xi", "xii", "xiii", "xiv", "xv"}
)

# Trailing words dropped from a first-author "name" like "{Planck Collaboration}".
COLLABORATION_WORDS = frozenset({"collaboration", "team", "group", "consortium"})

# LaTeX accent commands whose argument letter survives: \'e -> e, {\v c} -> c.
_ACCENT_COMMAND = re.compile(r"\\[`'\"^=~.]\s*\{?\s*([A-Za-z])\s*\}")
_ACCENT_LETTER_COMMAND = re.compile(r"\\[uvHtcdbkr]\s*\{?\s*([A-Za-z])\s*\}")
# Letter-like commands standing for one character: {\o} -> o, {\aa} -> a.
_LETTER_COMMAND = re.compile(r"\\(ae|AE|oe|OE|aa|AA|ss|[aAoOlLiij])\b")
_LETTER_MAP = {"aa": "a", "AA": "A"}
# Any remaining control sequence (formatting, symbols) is dropped.
_CONTROL_SEQUENCE = re.compile(r"\\[A-Za-z]+")

# Latin letters with no NFKD decomposition, mapped to their ASCII spelling.
_ASCII_LETTERS = str.maketrans(
    {
        "ø": "o",
        "Ø": "O",
        "æ": "ae",
        "Æ": "Ae",
        "œ": "oe",
        "Œ": "Oe",
        "ß": "ss",
        "đ": "d",
        "Đ": "D",
        "ł": "l",
        "Ł": "L",
        "þ": "th",
        "Þ": "Th",
    }
)


def clean_latex(text: str) -> str:
    """Fold LaTeX markup in *text* to plain letters: accents resolve, commands go."""
    text = _LETTER_COMMAND.sub(lambda m: _LETTER_MAP.get(m.group(0)[1:], m.group(0)[1:]), text)
    text = _CONTROL_SEQUENCE.sub(" ", text)
    text = _ACCENT_LETTER_COMMAND.sub(r"\1", text)
    text = _ACCENT_COMMAND.sub(r"\1", text)
    text = text.replace("{", "").replace("}", "").replace("\\", "")
    decomposed = unicodedata.normalize("NFKD", text.translate(_ASCII_LETTERS))
    return "".join(char for char in decomposed if not unicodedata.combining(char))


def first_author_last_name(author_field: str) -> str:
    """Extract the first author's last name as one alnum token.

    Handles ``{Last}, First`` (ADS style, including accent commands inside the
    braces), ``First Last``, fully braced names such as ``{van der Marel}``,
    and collaboration authors such as ``{Planck Collaboration}`` (the trailing
    collaboration word is dropped, so the key reads ``Planck2011_...``).
    """
    first_author = re.split(r"\s+and\s+", author_field, maxsplit=1, flags=re.IGNORECASE)[0].strip()
    fully_braced = first_author.startswith("{") and first_author.endswith("}")
    body = first_author[1:-1].strip() if fully_braced else first_author
    if "," in body:
        surname = body.split(",", 1)[0]
    elif fully_braced:
        surname = body
    else:
        tokens = body.split()
        surname = tokens[-1] if len(tokens) > 1 else body

    words = clean_latex(surname).split()
    while words and words[-1].lower() in COLLABORATION_WORDS:
        words.pop()
    # Hyphens and apostrophes stay part of the name ("Ballesteros-Paredes"
    # -> "BallesterosParedes", "O'Dell" -> "ODell"); purely punctuation
    # tokens vanish.
    return "".join(re.sub(r"[^0-9A-Za-z]", "", word) for word in words)


def significant_title_words(title: str) -> list[str]:
    """Return the *title*'s identifying words, PascalCased, in order.

    Inline math is dropped; stopwords, roman-numeral series numbers, single
    characters, and pure numbers are skipped. Hyphenated compounds split into
    their parts ("star-formation" -> "Star", "Formation").
    """
    without_math = re.sub(r"\$[^$]*\$", " ", title)
    words: list[str] = []
    for token in clean_latex(without_math).split():
        for part in re.split(r"[^0-9A-Za-z]+", token):
            if len(part) < 2 or part.isdigit():
                continue
            if part.lower() in STOPWORDS or part.lower() in ROMAN_NUMERALS:
                continue
            words.append(part[0].upper() + part[1:])
    return words


def entry_year(entry: dict[str, str]) -> str:
    """Return the entry's four-digit year (``date`` field as fallback)."""
    for field in ("year", "date"):
        match = re.search(r"\d{4}", str(entry.get(field, "")))
        if match:
            return match.group(0)
    return ""


def plan_key_renames(
    entries: list[dict[str, str]],
    words: int = DEFAULT_KEYWORD_WORDS,
    extra_occupied: frozenset[str] = frozenset(),
) -> tuple[list[tuple[str, str]], list[tuple[str, str]]]:
    """Compute the ``(old, new)`` renames that normalize every entry key.

    Returns ``(renames, skipped)``; *skipped* holds ``(key, reason)`` pairs
    for entries left untouched (missing author, year, or title words). Key
    collisions resolve by extending the keywords (4th, 5th, ... word), then
    by a letter on the year (``Smith2020a_...``). Entries already matching
    their generated key are not renamed, so re-running is a no-op.
    *extra_occupied* seeds keys that generated keys must not collide with
    (e.g. keys already present in the target .bib file).
    """
    ids = [entry["ID"] for entry in entries]
    duplicated = sorted({key for key in ids if ids.count(key) > 1})
    if duplicated:
        raise ValueError(f"duplicate entry key(s) in file: {', '.join(duplicated)}; fix first")

    parsed = [
        (
            entry,
            first_author_last_name(entry.get("author", "")),
            entry_year(entry),
            significant_title_words(entry.get("title", "")),
        )
        for entry in entries
    ]
    # Skipped entries keep their old key, which stays occupied for everyone.
    occupied: dict[str, str] = {key: key for key in extra_occupied}
    occupied.update(
        {
            entry["ID"]: entry["ID"]
            for entry, name, year, title_words in parsed
            if not (name and year and title_words)
        }
    )

    renames: list[tuple[str, str]] = []
    skipped: list[tuple[str, str]] = []
    for entry, name, year, title_words in parsed:
        if not name:
            skipped.append((entry["ID"], "no usable author name"))
            continue
        if not year:
            skipped.append((entry["ID"], "no year"))
            continue
        if not title_words:
            skipped.append((entry["ID"], "no significant title words"))
            continue

        prefix = f"{name}{year}_"
        first_count = min(words, len(title_words))
        candidates = [
            prefix + "".join(title_words[:count])
            for count in range(first_count, len(title_words) + 1)
        ]
        final = next((key for key in candidates if key not in occupied), None)
        if final is None:
            base = "".join(title_words[:first_count])
            final = next(
                (
                    f"{name}{year}{letter}_{base}"
                    for letter in string.ascii_lowercase
                    if f"{name}{year}{letter}_{base}" not in occupied
                ),
                None,
            )
        if final is None:
            skipped.append((entry["ID"], "no free key available"))
            occupied[entry["ID"]] = entry["ID"]
            continue
        occupied[final] = entry["ID"]
        if final != entry["ID"]:
            renames.append((entry["ID"], final))
    return renames, skipped


def apply_key_renames(text: str, renames: list[tuple[str, str]]) -> str:
    """Patch the entry heads named in *renames*, leaving all other bytes alone."""
    spans = {raw.key: raw for raw in iter_raw_entries(text)}
    replacements = []
    for old, new in renames:
        raw = spans.get(old)
        if raw is None:
            raise ValueError(f"entry key '{old}' not found in raw text")
        replacements.append((raw.key_start, raw.key_end, new))
    for key_start, key_end, new in sorted(replacements, reverse=True):
        text = text[:key_start] + new + text[key_end:]
    return text


def autokey_file(
    bib_file: str, words: int = DEFAULT_KEYWORD_WORDS, dry_run: bool = False
) -> tuple[list[tuple[str, str]], list[tuple[str, str]]]:
    """Normalize the keys of *bib_file*; see :func:`plan_key_renames`."""
    text = Path(bib_file).read_text(encoding="utf-8")
    entries = parse_entries(text)
    if len(entries) != len(list(iter_raw_entries(text))):
        raise ValueError("raw entry scan disagrees with the parser; refusing to edit")
    renames, skipped = plan_key_renames(entries, words)
    if renames and not dry_run:
        Path(bib_file).write_text(apply_key_renames(text, renames), encoding="utf-8")
    return renames, skipped


COMMAND = "autokey"
COMMAND_HELP = "Rename all entry keys to {FirstAuthorLast}{Year}_{Keywords} in place"


def add_subparser(subparsers: argparse._SubParsersAction) -> None:
    """Register the ``autokey`` subcommand on *subparsers*."""
    parser = subparsers.add_parser(COMMAND, help=COMMAND_HELP)
    parser.add_argument("bib_file", help=".bib file to edit in place")
    parser.add_argument(
        "--words",
        type=int,
        default=DEFAULT_KEYWORD_WORDS,
        metavar="N",
        help=f"number of title words in the keyword part (default: {DEFAULT_KEYWORD_WORDS})",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="only print the planned renames; write nothing",
    )
    parser.set_defaults(func=run)


def run(args: argparse.Namespace) -> None:
    """Handle ``bib autokey``: rename entry keys to the standard convention."""
    renames, skipped = autokey_file(args.bib_file, words=args.words, dry_run=args.dry_run)
    verb = "Would rename" if args.dry_run else "Renamed"
    for old, new in renames:
        print(f"{verb} {old} -> {new}")
    for key, reason in skipped:
        print(f"Skipped {key} ({reason})")
    print(f"{verb} {len(renames)} key(s), skipped {len(skipped)}.")

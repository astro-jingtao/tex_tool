"""Decide which project files ship with the submission.

A project file ships when a source keeps it and no list removes it::

    ships = (auto-discovered OR held) AND NOT ignored

Auto-discovered content is what the document itself names, read from the
flattened main file after ``latexpand``: the main ``.tex``; the image files
a figure command resolves to (``FigureReferences`` — graphicx resolution
semantics); the class and package files the document names — the ``.cls``
of ``\\documentclass``, the ``.sty`` of every ``\\usepackage``/
``\\RequirePackage`` — and, recursively, what a found class or package file
names itself: the classes of ``\\LoadClass``/``\\LoadClassWithOptions``,
further packages, and the files its ``\\input``/``\\InputIfFileExists``
read; the ``<stem>.bbl`` beside the main file when it exists (arXiv runs
no bibtex — a document using ``\\bibliography`` must have one, and the
pipeline refuses to run without it). A TeX name resolves against the
project root — the compile's working directory — ignoring case; a name
the project does not hold is one TeX supplies, with nothing to ship.

The hold and ignore lists are the user's, their patterns matched against
project-relative paths. Hold keeps a file unconditionally — one no text scan
can see, such as the icon a class loads conditionally; ignore removes one
unconditionally. Ignore ranks above hold, and both rank above
auto-discovery, with one limit: ignore cannot remove the main file or the
``.bbl`` a ``\\bibliography`` document needs. An ignored class or package
file is never read, so the scan does not continue through it: what only it
named stays behind, what a shipping file names as well still ships.

A file outside these sources — a ``.bst``, a file the main text names with
a command outside the figure family — ships only through the hold list.
With verification on, a missing file surfaces as a compile failure of the
flattened output; with ``--no-verify`` it ships silently missing.
"""

from collections.abc import Callable, Iterable, Iterator, Sequence
from dataclasses import dataclass, field
from fnmatch import translate
from pathlib import Path
import posixpath
import re
import shutil
from typing import Optional

from tex_tool.submit.figs import IMAGE_SUFFIXES, FigureReferences
from tex_tool.submit.verify import BUILD_ARTIFACT_SUFFIXES

_REGEX_PREFIX = "re:"
NON_PDF_ARTIFACT_SUFFIXES = frozenset(BUILD_ARTIFACT_SUFFIXES) - {".pdf"}

MAIN = "main"
FIGURE = "figure"
CLASS = "class"
PACKAGE = "package"
INPUT = "input"
BBL = "bbl"
HOLD = "hold"

_CLASS_STATEMENT = re.compile(
    r"\\(?:documentclass|LoadClass(?:WithOptions)?)(?:\[[^\]]*\])?\s*\{([^}]+)\}"
)
_PACKAGE_STATEMENT = re.compile(
    r"\\(?:usepackage|RequirePackage(?:WithOptions)?)(?:\[[^\]]*\])?\s*\{([^}]+)\}"
)
_INPUT_STATEMENT = re.compile(r"\\(?:input|InputIfFileExists)\s*\{([^}\\]+)\}")


@dataclass(frozen=True)
class Pattern:
    """One line of a hold or ignore list, compiled to match project-relative paths.

    A glob matches the whole path; a regular expression (``re:`` prefix) is
    searched in it.
    """

    text: str
    regex: re.Pattern
    whole_path: bool

    def matches(self, rel: str) -> bool:
        """Whether the pattern matches the project-relative path *rel*."""
        found = self.regex.fullmatch(rel) if self.whole_path else self.regex.search(rel)
        return found is not None


def parse_patterns(text: str, source: str) -> tuple[Pattern, ...]:
    """Parse a hold or ignore list: one pattern per line.

    Blank lines and ``#`` lines are skipped. A line is a glob that must match
    the whole project-relative path — a plain file name is a glob without
    wildcards — unless it carries the ``re:`` prefix, which makes it a Python
    regular expression searched anywhere in the path (anchor it with ``^`` and
    ``$`` to match the whole path). An invalid regular expression is an error
    naming the file and line; *source* names the file.
    """
    patterns = []
    for number, line in enumerate(text.splitlines(), start=1):
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        is_regex = stripped.startswith(_REGEX_PREFIX)
        if is_regex:
            expression = stripped[len(_REGEX_PREFIX) :]
            try:
                regex = re.compile(expression)
            except re.error as error:
                raise ValueError(
                    f"{source}, line {number}: invalid regular expression {expression!r}: {error}"
                ) from error
        else:
            regex = re.compile(translate(stripped))
        patterns.append(Pattern(stripped, regex, whole_path=not is_regex))
    return tuple(patterns)


def load_patterns(path: Optional[Path]) -> tuple[Pattern, ...]:
    """Patterns of the list file *path*; no patterns when there is no file."""
    if path is None:
        return ()
    if not path.is_file():
        raise ValueError(f"list file not found: {path}")
    return parse_patterns(path.read_text(encoding="utf-8"), path)


@dataclass(frozen=True)
class KeptFile:
    """A project file that ships, with the source keeping it."""

    path: str
    origin: str


@dataclass
class RetentionPlan:
    """Which project files ship, and why the others do not."""

    kept: list[KeptFile] = field(default_factory=list)
    ignored: list[tuple[str, Pattern]] = field(default_factory=list)
    dropped: list[str] = field(default_factory=list)
    unmatched: list[tuple[str, Pattern]] = field(default_factory=list)


def inventory(root: Path) -> list[str]:
    """Project-relative paths of the files under *root* a submission can ship, sorted.

    Build artifacts other than PDFs — auxiliary files, logs, outlines, of
    any stem — are left out: no submission ships them, so they are neither
    listed nor holdable.
    """
    return sorted(
        path.relative_to(root).as_posix()
        for path in root.rglob("*")
        if path.is_file() and path.suffix not in NON_PDF_ARTIFACT_SUFFIXES
    )


def _first_match(patterns: Sequence[Pattern], rel: str) -> Optional[Pattern]:
    return next((pattern for pattern in patterns if pattern.matches(rel)), None)


def _statements(text: str, follow_inputs: bool) -> Iterator[tuple[str, str]]:
    """(origin, file name) of every class, package, and — when *follow_inputs* — input statement.

    A class statement names one ``.cls``; a package statement names a
    comma-separated list of ``.sty`` files; an input statement names its
    file as written (``\\input{foo}`` reads ``foo.tex`` or ``foo``). A name
    carrying a backslash (``\\jobname.rty``) is a macro's, not a file's.
    """
    for match in _CLASS_STATEMENT.finditer(text):
        yield CLASS, f"{match.group(1).strip()}.cls"
    for match in _PACKAGE_STATEMENT.finditer(text):
        for name in match.group(1).split(","):
            if name.strip():
                yield PACKAGE, f"{name.strip()}.sty"
    if follow_inputs:
        for match in _INPUT_STATEMENT.finditer(text):
            yield INPUT, f"{match.group(1).strip()}.tex"
            yield INPUT, match.group(1).strip()


def _dependency_files(
    paths: Sequence[str], text: str, read_file: Callable[[str], str]
) -> list[KeptFile]:
    """The class, package, and input files the document *text* names, directly or through them.

    A statement's file name resolves against the project-relative *paths*
    ignoring case — the compile runs in the project root, where TeX looks
    first. The main text names classes and packages only: its ``\\input``
    files are inlined by ``latexpand``. Every file found is read through
    *read_file* and scanned in turn, inputs included, until nothing new
    turns up.
    """
    available = {rel.casefold(): rel for rel in paths}
    found: dict[str, str] = {}
    pending = [(text, False)]
    while pending:
        current, follow_inputs = pending.pop(0)
        for origin, name in _statements(current, follow_inputs):
            rel = available.get(name.casefold())
            if rel is None or rel in found:
                continue
            found[rel] = origin
            pending.append((read_file(rel), True))
    return [KeptFile(rel, origin) for rel, origin in found.items()]


def _ignored_files(
    paths: Iterable[str], ignore: Sequence[Pattern], required: set[str]
) -> list[tuple[str, Pattern]]:
    """The files an ignore pattern removes; removing a required file is an error."""
    ignored = []
    for rel in paths:
        pattern = _first_match(ignore, rel)
        if pattern is None:
            continue
        if rel in required:
            raise ValueError(
                f"ignore pattern {pattern.text!r} removes {rel}, which the submission needs"
            )
        ignored.append((rel, pattern))
    return ignored


def _auto_discovered(
    paths: Sequence[str], text: str, bbl_name: str, read_file: Callable[[str], str]
) -> list[KeptFile]:
    """The files among *paths* the document *text* names (the main file excluded)."""
    references = FigureReferences(text)
    discovered = [
        KeptFile(rel, FIGURE)
        for rel in paths
        if posixpath.splitext(rel)[1].lower() in IMAGE_SUFFIXES
        and references.resolving_argument(rel) is not None
    ]
    discovered += _dependency_files(paths, text, read_file)
    if bbl_name in paths:
        discovered.append(KeptFile(bbl_name, BBL))
    return discovered


def _held_files(
    paths: Iterable[str], keep_set: set[str], hold: Sequence[Pattern]
) -> list[KeptFile]:
    """The files a hold pattern keeps on top of the auto-discovered ones."""
    return [
        KeptFile(rel, HOLD)
        for rel in paths
        if rel not in keep_set and _first_match(hold, rel) is not None
    ]


def plan_retention(
    paths: Sequence[str],
    main_name: str,
    text: str,
    bbl_required: bool,
    *,
    read_file: Callable[[str], str],
    hold: Sequence[Pattern] = (),
    ignore: Sequence[Pattern] = (),
) -> RetentionPlan:
    """Decide which of the project-relative *paths* ship; see the module docstring.

    *text* is the flattened main file after ``latexpand``; *read_file*
    returns the text of a project file among *paths*, for the class and
    package scan; *bbl_required* says the document uses ``\\bibliography``,
    whose ``<stem>.bbl`` then must be among *paths* (checked by the
    caller) and cannot be ignored.
    """
    bbl_name = f"{posixpath.splitext(main_name)[0]}.bbl"
    required = {main_name, bbl_name} if bbl_required else {main_name}
    plan = RetentionPlan()
    plan.ignored = _ignored_files(paths, ignore, required)
    ignored_paths = {rel for rel, _ in plan.ignored}
    candidates = [rel for rel in paths if rel != main_name and rel not in ignored_paths]
    plan.kept = [
        KeptFile(main_name, MAIN),
        *_auto_discovered(candidates, text, bbl_name, read_file),
    ]
    keep_set = {kept.path for kept in plan.kept}
    held = _held_files(candidates, keep_set, hold)
    plan.kept += held
    keep_set.update(kept.path for kept in held)
    plan.dropped = sorted(set(paths) - keep_set - ignored_paths)
    plan.unmatched = [
        (kind, pattern)
        for kind, patterns in ((HOLD, hold), ("ignore", ignore))
        for pattern in patterns
        if not any(pattern.matches(rel) for rel in paths)
    ]
    return plan


def apply_retention(stage: Path, tree: Path, plan: RetentionPlan) -> list[str]:
    """Reduce *tree* to the kept files; return the paths copied in from *stage*.

    Files of *tree* outside the kept set are deleted and emptied directories
    removed. A kept file missing from *tree* — one the cleaning step dropped
    — is copied from the untouched staging copy *stage*.
    """
    kept = [file.path for file in plan.kept]
    kept_set = set(kept)
    for path in sorted(tree.rglob("*"), key=lambda p: len(p.parts), reverse=True):
        if path.is_dir():
            if not any(path.iterdir()):
                path.rmdir()
        elif path.relative_to(tree).as_posix() not in kept_set:
            path.unlink()
    copied = []
    for rel in kept:
        target = tree / rel
        if not target.exists():
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(stage / rel, target)
            copied.append(rel)
    return copied


def describe(plan: RetentionPlan) -> list[str]:
    """Report lines: what ships by which source, what was ignored, what stayed behind."""
    by_origin: dict[str, list[str]] = {}
    for kept in plan.kept:
        by_origin.setdefault(kept.origin, []).append(kept.path)
    figures = by_origin.get(FIGURE, [])
    segments = [f"{len(figures)} figure(s)" if figures else "no figures"]
    labels = ((CLASS, "class"), (PACKAGE, "package"), (INPUT, "input"), (BBL, "bbl"))
    segments += [
        f"{label} {path}" for origin, label in labels for path in by_origin.get(origin, [])
    ]
    if by_origin.get(HOLD):
        segments.append("held " + ", ".join(by_origin[HOLD]))
    lines = [f"Files kept: {len(plan.kept)} — " + ", ".join(segments)]
    lines += _not_shipped_lines(plan.dropped)
    if plan.ignored:
        lines.append(
            "Ignored — " + ", ".join(f"{rel} ({pattern.text})" for rel, pattern in plan.ignored)
        )
    lines += [
        f"Note: {kind} pattern matches no project file: {pattern.text}"
        for kind, pattern in plan.unmatched
    ]
    return lines


def _not_shipped_lines(dropped: Sequence[str]) -> list[str]:
    """The ``Not shipped`` lines for the project files that stay behind, by group."""
    if not dropped:
        return ["Not shipped: nothing — every project file ships."]
    at_root = [rel for rel in dropped if "/" not in rel]
    other_tex = [rel for rel in at_root if rel.endswith(".tex")]
    counts: dict[str, int] = {}
    for rel in dropped:
        if "/" in rel:
            top = rel.split("/", 1)[0]
            counts[top] = counts.get(top, 0) + 1
    lines = []
    rest = [rel for rel in at_root if not rel.endswith(".tex")]
    if rest:
        lines.append("Not shipped, project root: " + ", ".join(rest))
    if other_tex:
        lines.append(
            "Not shipped, other .tex files (inlined when referenced): " + ", ".join(other_tex)
        )
    if counts:
        lines.append(
            "Not shipped, subdirectories: "
            + ", ".join(f"{top}/ ({count})" for top, count in sorted(counts.items()))
        )
    return lines

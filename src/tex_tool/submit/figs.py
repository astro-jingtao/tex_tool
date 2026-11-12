"""Flatten figure files into the output root, like some journals require.

A submission tree of ``figs/fig1.pdf`` + ``\\includegraphics{figs/fig1.pdf}``
becomes ``fig1.pdf`` + ``\\includegraphics{fig1.pdf}``. Every image file in
a subdirectory of the flattened tree moves to the root; references with an
explicit path are rewritten to the bare name — only references that name a
moved file (with or without extension) are touched, bare names resolved via
``\\graphicspath`` stay as they are — and ``\\graphicspath`` entries whose
directories the move emptied drop out of the list. The same applies to the
AASTeX figure macros (``\\plotone``, ``\\plottwo``, ``\\plotfiddle``, and
the gridline family ``\\fig``/``\\leftfig``/``\\rightfig``/``\\boxedfig``/
``\\rotatefig``): their file arguments are rewritten when they name a moved
file. Two different directories may not ship images with the same stem —
graphicx resolves bare names by extension, so the rewrite would silently
point both references at one file; that is an error the user resolves by
renaming.
"""

from pathlib import Path
import re

IMAGE_SUFFIXES = {".pdf", ".png", ".jpg", ".jpeg", ".eps"}

_INCLUDEGRAPHICS = re.compile(r"\\includegraphics\s*(?:\[[^\]]*\])?\s*\{([^}]+)\}")
_GRAPHICSPATH = re.compile(r"^[ \t]*\\graphicspath\s*\{(.*)\}[ \t]*$", re.MULTILINE)
_PATH_ENTRY = re.compile(r"\{([^}]*)\}")

# AASTeX figure macros (aastex701.cls): name, brace-argument count, and
# which argument positions hold a file name. The rewrite below only ever
# replaces an argument that names a moved file, so a same-named macro from
# another package is untouched unless its argument really is one of the
# moved images.
_AASTEX_FIGURE_MACROS = (
    ("plotone", 1, (1,)),
    ("plottwo", 2, (1, 2)),
    ("plotfiddle", 7, (1,)),
    ("fig", 3, (1,)),
    ("leftfig", 3, (1,)),
    ("rightfig", 3, (1,)),
    ("boxedfig", 3, (1,)),
    ("rotatefig", 4, (2,)),
)


def _argument_pattern(arg_count: int, file_args: tuple[int, ...]) -> str:
    """Brace-argument sequence of a macro; file positions capture, others just match."""
    return "".join(
        r"\s*\{([^}]*)\}" if position in file_args else r"\s*\{[^}]*\}"
        for position in range(1, arg_count + 1)
    )


_PLOT_COMMANDS = tuple(
    (re.compile(r"\\" + name + _argument_pattern(count, file_args)), file_args)
    for name, count, file_args in _AASTEX_FIGURE_MACROS
)


def _normalized(argument: str) -> str:
    """Reference argument with forward slashes and no leading ``./``."""
    cleaned = argument.strip().replace("\\", "/")
    while cleaned.startswith("./"):
        cleaned = cleaned[2:]
    return cleaned


def _figure_arguments(text: str) -> set[str]:
    """Normalized file arguments of every figure command in *text*."""
    arguments: set[str] = set()
    for match in _INCLUDEGRAPHICS.finditer(text):
        arguments.add(_normalized(match.group(1)))
    for pattern, _file_args in _PLOT_COMMANDS:
        for match in pattern.finditer(text):
            for group in range(1, (match.lastindex or 0) + 1):
                arguments.add(_normalized(match.group(group)))
    return arguments


def graphicspath_dirs(text: str) -> set[str]:
    """Directories the ``\\graphicspath`` statements of *text* declare.

    The working directory ``.`` is always included — it is where graphicx
    resolves bare names when no ``\\graphicspath`` is declared.
    """
    dirs = {"."}
    for statement in _GRAPHICSPATH.finditer(text):
        for entry in _PATH_ENTRY.findall(statement.group(1)):
            normalized = _normalized(entry).rstrip("/")
            dirs.add(normalized or ".")
    return dirs


def unreferenced_images(tree: Path, main_name: str, encoding: str = "utf-8") -> list[Path]:
    """Subdirectory images of *tree* no figure command of the main file resolves to.

    Resolution mirrors graphicx: an argument carrying a directory matches
    only that exact path (with or without extension); a bare argument
    matches by name or stem inside a ``\\graphicspath`` directory only.
    Images at the tree root are never listed — classes load root files
    conditionally (AASTeX picks up ``orcid-ID.png`` that way), beyond
    what a scan of the main file sees.
    """
    text = (tree / main_name).read_text(encoding=encoding)
    arguments = {argument.casefold() for argument in _figure_arguments(text)}
    dirs = {entry.casefold() for entry in graphicspath_dirs(text)}
    unreferenced = []
    for path in sorted(tree.rglob("*")):
        if not path.is_file() or path.parent == tree or path.suffix.lower() not in IMAGE_SUFFIXES:
            continue
        rel = path.relative_to(tree).as_posix()
        directory = rel.rsplit("/", 1)[0] if "/" in rel else "."
        name, stem = path.name.casefold(), path.stem.casefold()
        rel_cf = rel.casefold()
        suffixless = rel_cf[: -len(path.suffix)].casefold() if path.suffix else rel_cf
        resolved = any(
            ("/" in argument and argument in (rel_cf, suffixless))
            or (
                "/" not in argument
                and directory.casefold() in dirs
                and argument in (name, stem)
            )
            for argument in arguments
        )
        if not resolved:
            unreferenced.append(path)
    return unreferenced


def flatten_figures(tree: Path, main_name: str, encoding: str = "utf-8") -> list[str]:
    """Move every subdirectory image of *tree* to its root; rewrite references.

    Returns the log lines describing the moves. The ``main_name`` file
    inside *tree* is edited in place; directories the move empties are
    removed. Nothing is written when the tree has no subdirectory images.
    """
    main_path = tree / main_name
    images = sorted(
        path
        for path in tree.rglob("*")
        if path.is_file() and path.suffix.lower() in IMAGE_SUFFIXES and path.parent != tree
    )
    if not images:
        return []

    targets: set[Path] = set()
    for image in images:
        target = tree / image.name
        if target in targets or target.exists():
            raise ValueError(f"figure name collision at the root: {image.name}")
        targets.add(target)
    stem_dirs: dict[str, Path] = {}
    for image in images:
        first_dir = stem_dirs.setdefault(image.stem, image.parent)
        if first_dir != image.parent:
            raise ValueError(
                f"figure stem collision across directories: '{image.stem}' in both "
                f"{first_dir.name}/ and {image.parent.name}/ — rename one of the files"
            )

    log: list[str] = []
    ancestors = {parent for image in images for parent in image.parents if tree in parent.parents}
    for image in images:
        image.replace(tree / image.name)
        log.append(f"moved {image.relative_to(tree).as_posix()} -> {image.name}")
    for directory in sorted(ancestors, key=lambda p: len(p.parts), reverse=True):
        if directory.is_dir() and not any(directory.iterdir()):
            directory.rmdir()

    rewrite = {
        _normalized(f"{image.relative_to(tree).parent.as_posix()}/{part}"): ending
        for image in images
        for part, ending in ((image.stem, image.stem), (image.name, image.name))
    }
    text = main_path.read_text(encoding=encoding)
    rewritten = _INCLUDEGRAPHICS.sub(lambda m: _rewrite_argument(m, rewrite), text)
    rewritten = _rewrite_plot_commands(rewritten, rewrite)
    rewritten = _GRAPHICSPATH.sub(lambda m: _rewrite_graphicspath(m, tree), rewritten)
    if rewritten != text:
        main_path.write_text(rewritten, encoding=encoding)
    return log


def _rewrite_plot_commands(text: str, rewrite: dict[str, str]) -> str:
    """Rewrite the AASTeX figure-macro file arguments across *text*."""
    for pattern, _file_args in _PLOT_COMMANDS:
        text = pattern.sub(lambda m: _substitute_arguments(m, rewrite), text)
    return text


def _substitute_arguments(match: re.Match, rewrite: dict[str, str]) -> str:
    """The matched macro call with every captured file argument rewritten.

    Only arguments naming a moved file change; spans are spliced, so equal
    argument texts and untouched trailing arguments (captions may carry
    nested braces) survive byte-for-byte. ``match.span`` offsets are
    absolute in the scanned text — rebased onto the matched call.
    """
    text = match.group(0)
    base = match.start()
    pieces = []
    consumed = 0
    for group in range(1, (match.lastindex or 0) + 1):
        start, end = match.span(group)
        replacement = rewrite.get(_normalized(match.group(group)))
        if replacement is not None:
            pieces.append(text[consumed : start - base])
            pieces.append(replacement)
            consumed = end - base
    pieces.append(text[consumed:])
    return "".join(pieces)


def _rewrite_argument(match: re.Match, rewrite: dict[str, str]) -> str:
    """One ``\\includegraphics`` match with its path argument rewritten."""
    argument = _normalized(match.group(1))
    if argument in rewrite:
        return match.group(0).replace(match.group(1), rewrite[argument])
    return match.group(0)


def _rewrite_graphicspath(match: re.Match, tree: Path) -> str:
    """One ``\\graphicspath`` line with moved-away directories dropped.

    Only entries whose directory no longer exists (removed by the move)
    drop out; an entry keeps its trailing slash exactly as written. When
    nothing informative survives (the working directory alone), the whole
    statement goes — it would state the default.
    """
    entries = [_normalized(entry) for entry in _PATH_ENTRY.findall(match.group(1))]
    kept = [entry for entry in entries if (tree / entry.rstrip("/")).is_dir()]
    if kept == entries:
        return match.group(0)
    if not kept or all(entry.rstrip("/") in ("", ".") for entry in kept):
        return ""
    return "\\graphicspath{" + "".join(f"{{{entry}}}" for entry in kept) + "}"

"""Flatten figure files into the output root, like some journals require.

A submission tree of ``figs/fig1.pdf`` + ``\\includegraphics{figs/fig1.pdf}``
becomes ``fig1.pdf`` + ``\\includegraphics{fig1.pdf}``. Every image file in
a subdirectory of the flattened tree moves to the root; references with an
explicit path are rewritten to the bare name, and ``\\graphicspath`` entries
whose directories the move emptied drop out of the list. Two different
directories may not ship images with the same stem — graphicx resolves bare
names by extension, so the rewrite would silently point both references at
one file; that is an error the user resolves by renaming.
"""

from pathlib import Path
import re

IMAGE_SUFFIXES = {".pdf", ".png", ".jpg", ".jpeg", ".eps"}

_INCLUDEGRAPHICS = re.compile(r"\\includegraphics\s*(?:\[[^\]]*\])?\s*\{([^}]+)\}")
_GRAPHICSPATH = re.compile(r"^[ \t]*\\graphicspath\s*\{(.*)\}[ \t]*$", re.MULTILINE)
_PATH_ENTRY = re.compile(r"\{([^}]*)\}")


def _normalized(argument: str) -> str:
    """Reference argument with forward slashes and no leading ``./``."""
    cleaned = argument.strip().replace("\\", "/")
    while cleaned.startswith("./"):
        cleaned = cleaned[2:]
    return cleaned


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
    rewritten = _GRAPHICSPATH.sub(lambda m: _rewrite_graphicspath(m, tree), rewritten)
    if rewritten != text:
        main_path.write_text(rewritten, encoding=encoding)
    return log


def _rewrite_argument(match: re.Match, rewrite: dict[str, str]) -> str:
    """One ``\\includegraphics`` match with its path argument rewritten."""
    argument = _normalized(match.group(1))
    if argument in rewrite:
        return match.group(0).replace(match.group(1), rewrite[argument])
    return match.group(0)


def _rewrite_graphicspath(match: re.Match, tree: Path) -> str:
    """One ``\\graphicspath`` line with moved-away directories dropped.

    Only entries whose directory no longer exists (removed by the move)
    drop out; an entry keeps its trailing slash exactly as written.
    """
    entries = [_normalized(entry) for entry in _PATH_ENTRY.findall(match.group(1))]
    kept = [entry for entry in entries if (tree / entry.rstrip("/")).is_dir()]
    if kept == entries:
        return match.group(0)
    if not kept:
        return ""
    return "\\graphicspath{" + "".join(f"{{{entry}}}" for entry in kept) + "}"

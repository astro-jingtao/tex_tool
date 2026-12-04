"""The per-project configuration file of ``tex-tool submit``.

``tex_tool.toml`` inside the project holds the command's configuration in one ``[submit]`` table, so a project carries its settings without command-line flags::

    [submit]
    main = "sample7.tex"  # the root file; detected when omitted
    output = "submit/arxiv"  # a relative path anchors at the project root
    compile_method = ["pdflatex -interaction=nonstopmode %DOC%.tex"]
    hold = ["orcid-ID.png"]
    ignore = ["*.bst"]
    target = "arxiv"  # or "aas"
    flatten_figures = false
    strip_unused_macros = false
    verify = true
    keep_pdf = false

Every key is optional. Every flag of ``submit run`` replaces the value of its own setting for one run — in both directions: a switch has a ``--no-`` form (``--verify``/``--no-verify``), and ``--hold``/``--ignore``/``--compile-method`` take their array written as in this file (``["orcid-ID.png", "*.bst"]``) — and ``--config FILE`` replaces the whole file. The file belongs to the tool: it is never staged and never ships with a submission.

Starting points ship with the package under ``templates/<name>.toml`` — one file per document class template — and ``tex-tool submit init`` copies one into a project as its ``tex_tool.toml``.
"""

import argparse
from dataclasses import dataclass
from pathlib import Path
import shutil
import sys
from typing import Optional

if sys.version_info >= (3, 11):
    import tomllib
else:
    import tomli as tomllib

CONFIG_FILENAME = "tex_tool.toml"
SUBMIT_TABLE = "submit"

TEMPLATES_DIRNAME = "templates"
COMMAND = "init"
COMMAND_HELP = "Write a template's configuration file into the project (tex_tool.toml)"

TARGETS = ("arxiv", "aas")


@dataclass(frozen=True)
class SubmitConfig:
    """The ``[submit]`` table of the configuration file; None where the file sets nothing.

    ``compile_method`` holds command lines and ``hold``/``ignore`` hold patterns,
    both as written.
    """

    main: Optional[str] = None
    output: Optional[str] = None
    compile_method: Optional[tuple[str, ...]] = None
    hold: Optional[tuple[str, ...]] = None
    ignore: Optional[tuple[str, ...]] = None
    target: Optional[str] = None
    flatten_figures: Optional[bool] = None
    strip_unused_macros: Optional[bool] = None
    verify: Optional[bool] = None
    keep_pdf: Optional[bool] = None


def discover_config(project: Path, explicit: Optional[str]) -> Optional[Path]:
    """The configuration file to read, resolved; None when the project carries none.

    *explicit* is the path ``--config`` named; without one, ``tex_tool.toml``
    inside the project applies when it exists.
    """
    if explicit is not None:
        return Path(explicit).resolve()
    discovered = project / CONFIG_FILENAME
    return discovered if discovered.is_file() else None


def load_config(path: Optional[Path]) -> SubmitConfig:
    """The configuration of the file *path*; every key unset when there is no file."""
    if path is None:
        return SubmitConfig()
    if not path.is_file():
        raise ValueError(f"configuration file not found: {path}")
    return parse_config(path.read_text(encoding="utf-8"), path)


def _wrong_type(source: Path, key: str, expected: str, value: object) -> ValueError:
    """The error for a value of the wrong type under ``submit.key``."""
    return ValueError(
        f"{source}: {SUBMIT_TABLE}.{key} must be {expected}, not {type(value).__name__}"
    )


def _string(source: Path, key: str, value: object) -> str:
    """A string value, as written."""
    if not isinstance(value, str):
        raise _wrong_type(source, key, "a string", value)
    return value


def _target(source: Path, key: str, value: object) -> str:
    """A target name among ``TARGETS``."""
    name = _string(source, key, value)
    if name not in TARGETS:
        raise ValueError(f'{source}: {SUBMIT_TABLE}.{key} must be "arxiv" or "aas", not {name!r}')
    return name


def _is_string_array(value: object) -> bool:
    """Whether *value* is a TOML array whose every item is a string."""
    return isinstance(value, list) and all(isinstance(item, str) for item in value)


def _string_array(source: Path, key: str, value: object) -> tuple[str, ...]:
    """An array of strings, as a tuple."""
    if not isinstance(value, list):
        raise _wrong_type(source, key, "an array of strings", value)
    if not _is_string_array(value):
        raise ValueError(f"{source}: {SUBMIT_TABLE}.{key} must be an array of strings")
    return tuple(value)


def _boolean(source: Path, key: str, value: object) -> bool:
    """A boolean value, as written."""
    if not isinstance(value, bool):
        raise _wrong_type(source, key, "a boolean", value)
    return value


# The schema of the [submit] table: every key with the check its value passes.
_CHECKS = {
    "main": _string,
    "output": _string,
    "target": _target,
    "compile_method": _string_array,
    "hold": _string_array,
    "ignore": _string_array,
    "flatten_figures": _boolean,
    "strip_unused_macros": _boolean,
    "verify": _boolean,
    "keep_pdf": _boolean,
}


def parse_config(text: str, source: Path) -> SubmitConfig:
    """Parse the configuration file *text*; the table is described in the module docstring.

    Every problem — invalid TOML, a table other than ``[submit]``, an unknown
    key, a value of the wrong type — is an error naming *source* and the key.
    """
    try:
        document = tomllib.loads(text)
    except tomllib.TOMLDecodeError as error:
        raise ValueError(f"{source}: invalid TOML: {error}") from error
    foreign = sorted(set(document) - {SUBMIT_TABLE})
    if foreign:
        raise ValueError(
            f"{source}: unknown table [{foreign[0]}]; the configuration lives in [{SUBMIT_TABLE}]"
        )
    table = document.get(SUBMIT_TABLE, {})
    unknown = sorted(set(table) - _CHECKS.keys())
    if unknown:
        raise ValueError(f"{source}: unknown key {SUBMIT_TABLE}.{unknown[0]}")
    values = {key: _CHECKS[key](source, key, value) for key, value in table.items()}
    return SubmitConfig(**values)


ARRAY_EXAMPLE = '["orcid-ID.png", "*.bst"]'


def parse_array(text: str) -> tuple[str, ...]:
    """The value of an array option on the command line: an array of strings
    written as in the configuration file — ``["orcid-ID.png", "*.bst"]`` —
    read with the configuration file's own parser.

    A value that is not such an array is an ``ArgumentTypeError``, which
    argparse reports as the error of that option.
    """
    try:
        value = tomllib.loads(f"value = {text}")["value"]
    except tomllib.TOMLDecodeError:
        value = None
    if not _is_string_array(value):
        raise argparse.ArgumentTypeError(
            f"an array of strings as in {CONFIG_FILENAME} was expected, "
            f"e.g. {ARRAY_EXAMPLE} (quote the whole array for the shell)"
        )
    return tuple(value)


def templates_dir() -> Path:
    """The directory of the configuration templates shipped with the package."""
    directory = Path(__file__).resolve().parent / TEMPLATES_DIRNAME
    if not directory.is_dir():
        raise FileNotFoundError(
            f"packaged configuration templates not found (looked in {directory})"
        )
    return directory


def available_templates() -> list[str]:
    """Names of the shipped configuration templates, sorted."""
    return sorted(path.stem for path in templates_dir().glob("*.toml"))


def template_path(template: str) -> Path:
    """The shipped configuration file of template *template*."""
    path = templates_dir() / f"{template}.toml"
    if not path.is_file():
        raise ValueError(
            f"unknown template {template!r}; available: {', '.join(available_templates())}"
        )
    return path


def init_config(project: Path, template: str) -> tuple[Path, bool]:
    """Copy the configuration template *template* into the project as its ``tex_tool.toml``.

    Returns the target path with whether it was written. A file already in
    place is left unchanged — the template is a starting point, never a
    replacement for the configuration the project carries.
    """
    target = project / CONFIG_FILENAME
    written = not target.exists()
    if written:
        shutil.copy2(template_path(template), target)
    return target, written


def add_subparser(subparsers: argparse._SubParsersAction) -> None:
    """Register the ``submit init`` subcommand on the ``submit`` group's *subparsers*."""
    parser = subparsers.add_parser(COMMAND, help=COMMAND_HELP)
    parser.add_argument(
        "project_dir",
        nargs="?",
        default=".",
        help="LaTeX project directory (default: the current directory)",
    )
    choice = parser.add_mutually_exclusive_group(required=True)
    choice.add_argument(
        "-t",
        "--template",
        metavar="NAME",
        help="configuration template to write as tex_tool.toml (see --list for the names)",
    )
    choice.add_argument(
        "--list",
        action="store_true",
        help="print the template directory and its templates; write nothing",
    )
    parser.set_defaults(func=run)


def run(args: argparse.Namespace) -> None:
    """Handle ``submit init``: write a template's file, or list the templates."""
    root = templates_dir()
    if args.list:
        print(f"Template directory: {root}")
        for name in available_templates():
            print(f"  {name}")
        return
    project = Path(args.project_dir).resolve()
    if not project.is_dir():
        raise ValueError(f"project directory not found: {args.project_dir}")
    path, written = init_config(project, args.template)
    print(f"Wrote {path}" if written else f"Exists, left unchanged: {path}")
    print(f"Template directory: {root}")

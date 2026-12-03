"""The per-project configuration directory of ``tex-tool submit``.

``.tex-tool/`` inside the project holds the run's configuration in files of fixed names, so a project carries its settings without command-line flags: ``compile-method.txt`` (the verification build), ``hold.txt`` and ``ignore.txt`` (the two file lists of the retention step). A flag naming a file (``--compile-method``, ``--hold``, ``--ignore``) replaces the directory's file of the same kind. The directory is tool state: it is never staged and never ships with a submission.

Starting points for the list files ship with the package under ``templates/<name>/`` — one directory per document class template — and ``tex-tool submit init`` copies them into a project's configuration directory.
"""

import argparse
from pathlib import Path
import shutil
from typing import Optional

CONFIG_DIRNAME = ".tex-tool"
COMPILE_METHOD_FILENAME = "compile-method.txt"
HOLD_FILENAME = "hold.txt"
IGNORE_FILENAME = "ignore.txt"

TEMPLATES_DIRNAME = "templates"
COMMAND = "init"
COMMAND_HELP = "Write a template's configuration files into the project's .tex-tool/ directory"


def resolve_config_file(project: Path, explicit: Optional[str], filename: str) -> Optional[Path]:
    """The configuration file of kind *filename* to read, or None when there is none.

    *explicit* is the path a command-line flag named; without one, the file of
    that name inside the project's configuration directory applies when it
    exists.
    """
    if explicit is not None:
        return Path(explicit)
    discovered = project / CONFIG_DIRNAME / filename
    return discovered if discovered.is_file() else None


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
    return sorted(path.name for path in templates_dir().iterdir() if path.is_dir())


def template_files(template: str) -> list[Path]:
    """The files of template *template*, by path relative to its directory, sorted."""
    root = templates_dir() / template
    if not root.is_dir():
        raise ValueError(
            f"unknown template {template!r}; available: {', '.join(available_templates())}"
        )
    return sorted(path.relative_to(root) for path in root.rglob("*") if path.is_file())


def init_config(project: Path, template: str) -> list[tuple[Path, bool]]:
    """Copy the files of *template* into the project's configuration directory.

    Returns each destination path with whether it was written. A file already
    in place is left unchanged — the template is a starting point, never a
    replacement for what the project carries.
    """
    config = project / CONFIG_DIRNAME
    config.mkdir(exist_ok=True)
    result = []
    for rel in template_files(template):
        target = config / rel
        written = not target.exists()
        if written:
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(templates_dir() / template / rel, target)
        result.append((target, written))
    return result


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
        help="configuration template to write into .tex-tool/ (see --list for the names)",
    )
    choice.add_argument(
        "--list",
        action="store_true",
        help="print the template directory and its templates; write nothing",
    )
    parser.set_defaults(func=run)


def run(args: argparse.Namespace) -> None:
    """Handle ``submit init``: write a template's files, or list the templates."""
    root = templates_dir()
    if args.list:
        print(f"Template directory: {root}")
        for name in available_templates():
            files = ", ".join(path.as_posix() for path in template_files(name))
            print(f"  {name}: {files}")
        return
    project = Path(args.project_dir).resolve()
    if not project.is_dir():
        raise ValueError(f"project directory not found: {args.project_dir}")
    for path, written in init_config(project, args.template):
        print(f"Wrote {path}" if written else f"Exists, left unchanged: {path}")
    print(f"Template directory: {root}")

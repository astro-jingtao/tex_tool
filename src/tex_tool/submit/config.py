"""The per-project configuration directory of ``tex-tool submit``.

``.tex-tool/`` inside the project holds the run's configuration in files of fixed names, so a project carries its settings without command-line flags: ``compile-method.txt`` (the verification build), ``hold.txt`` and ``ignore.txt`` (the two file lists of the retention step). A flag naming a file (``--compile-method``, ``--hold``, ``--ignore``) replaces the directory's file of the same kind. The directory is tool state: it is never staged and never ships with a submission.
"""

from pathlib import Path
from typing import Optional

CONFIG_DIRNAME = ".tex-tool"
COMPILE_METHOD_FILENAME = "compile-method.txt"
HOLD_FILENAME = "hold.txt"
IGNORE_FILENAME = "ignore.txt"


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

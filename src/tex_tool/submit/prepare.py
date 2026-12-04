"""Prepare a flattened, submission-ready copy of a LaTeX project.

The original project is never modified — every step runs on a temp copy:

1. ``arxiv_latex_cleaner`` strips comments from the ``.tex`` files and
   writes its output tree. Which files ship is not the cleaner's decision:
   step 3 makes it. (arXiv runs no bibtex: for documents using
   ``\\bibliography`` the ``.bbl`` ships instead and must already exist
   next to the main file.)
2. ``latexpand`` flattens ``\\input``/``\\include`` into the single main
   ``.tex``; the leftover ``.tex`` files are deleted.
3. File retention (``tex_tool.submit.retention``): the deliverable keeps
   the main file, the images its figure commands resolve to, the class and
   package files it names (and those name in turn), its ``.bbl``, and the
   files of the project's hold list; the ignore list removes. Everything
   else stays behind.
4. With ``--flatten-figures``: subdirectory images move to the output root
   and ``\\includegraphics``/``\\graphicspath`` references are rewritten.
5. Target-specific line numbers: checked, never edited — ``arxiv`` refuses
   a document with line numbers active, ``aas`` refuses one without.
6. Unused macro definitions are reported (and optionally stripped).
7. Unless ``--no-verify``: a three-way compile comparison — the original
   project (through its existing ``<stem>.pdf``, which the user's own build
   must have produced — the pipeline never compiles the original), the
   staged copy, and the flattened output — with the compile method taken
   from ``--compile-method`` when given, else ``compile_method`` in the
   project's ``tex_tool.toml`` when set, else the project's VSCode LaTeX
   Workshop settings when usable (default fallback: pdflatex twice).
   Original vs staged copy validates the method; staged copy vs output
   validates the processing. ``--keep-pdf`` leaves the PDF compiled from
   the flattened output in the output directory; under ``--no-verify`` the
   output is compiled once for that purpose.

The project's ``tex_tool.toml`` (``[submit]`` table — see
``tex_tool.submit.config``) supplies every setting — the root file, the
output directory, the compile method, the two file lists and the switches
(``target``, ``flatten_figures``, ``strip_unused_macros``, ``verify``,
``keep_pdf``); a flag given by hand wins for its own setting.
"""

import argparse
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import time
from typing import Optional, TypeVar

from tex_tool.submit import linenumbers
from tex_tool.submit.config import (
    CONFIG_FILENAME,
    SUBMIT_TABLE,
    TARGETS,
    SubmitConfig,
    discover_config,
    load_config,
    parse_array,
)
from tex_tool.submit.figs import flatten_figures
from tex_tool.submit.macros import scan_unused, strip_unused
from tex_tool.submit.retention import (
    Pattern,
    apply_retention,
    describe,
    inventory,
    parse_patterns,
    plan_retention,
)
from tex_tool.submit.verify import (
    BUILD_ARTIFACT_SUFFIXES,
    CompileStep,
    compile_and_extract,
    compile_pdf,
    diff_texts,
    parse_compile_method,
    pdf_text,
    resolve_compile_method,
)

COMMAND = "run"
COMMAND_HELP = "Prepare a flattened, submission-ready copy of a LaTeX project"

DEFAULT_TARGET = "arxiv"
DEFAULT_SUBMIT_DIRNAME = "submit"
GIT_DIRNAME = ".git"
ARXIV_SOURCE_LIMIT = 50 * 1024 * 1024  # bytes; arXiv hard limit on source size


@dataclass(frozen=True)
class SubmitOptions:
    """Everything ``submit run`` does beyond locating the project.

    A value given here wins over the project's configuration file for its
    own setting; ``None`` leaves the setting to the file or the default.
    ``config`` names a configuration file (``--config``) that replaces the
    project's ``tex_tool.toml``; ``compile_method`` holds command lines and
    ``hold``/``ignore`` hold patterns, each as written in the array the flag
    took (``--compile-method``, ``--hold``, ``--ignore``).
    """

    config: Optional[str] = None
    output_dir: Optional[str] = None
    main_tex: Optional[str] = None
    target: Optional[str] = None
    flatten_figures: Optional[bool] = None
    strip_unused_macros: Optional[bool] = None
    compile_method: Optional[Sequence[str]] = None
    hold: Optional[Sequence[str]] = None
    ignore: Optional[Sequence[str]] = None
    verify: Optional[bool] = None
    keep_pdf: Optional[bool] = None


DEFAULT_OPTIONS = SubmitOptions()


@dataclass(frozen=True)
class RunSettings:
    """The run's switches, each resolved: what the flag gave, else what the
    configuration file holds, else the default."""

    target: str
    flatten_figures: bool
    strip_unused_macros: bool
    verify: bool
    keep_pdf: bool


def _read_tex(path: Path) -> tuple[str, str]:
    """Read a .tex file as UTF-8, falling back to latin-1; text and encoding."""
    try:
        return path.read_text(encoding="utf-8"), "utf-8"
    except UnicodeDecodeError:
        return path.read_text(encoding="latin-1"), "latin-1"


def find_main_tex(project_dir: Path, excluded: Optional[set[Path]] = None) -> str:
    """Name of the root .tex (contains ``\\documentclass``, referenced by none).

    Paths under *excluded* directories (e.g. previous submit outputs) are
    invisible to the search.
    """
    excluded = excluded or set()
    candidates = [
        path for path in project_dir.rglob("*.tex") if not any(d in path.parents for d in excluded)
    ]
    texts = {path: _read_tex(path)[0] for path in candidates}
    referenced = {
        Path(match.group(1).strip()).stem
        for text in texts.values()
        for match in re.finditer(r"\\(?:input|include)\s*\{([^}]+)\}", text)
    }
    roots = sorted(
        path.name
        for path, text in texts.items()
        if path.parent == project_dir and "\\documentclass" in text and path.stem not in referenced
    )
    if not roots:
        raise ValueError(f"no root .tex with \\documentclass found under {project_dir}")
    if len(roots) > 1:
        raise ValueError(f"multiple root .tex candidates: {', '.join(roots)}; pass --main")
    return roots[0]


def _run_cleaner(stage: Path) -> Path:
    """Run arxiv_latex_cleaner on *stage*; return its ``_arXiv`` output folder."""
    result = subprocess.run(
        ["arxiv_latex_cleaner", str(stage)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    if result.returncode != 0:
        raise RuntimeError(f"arxiv_latex_cleaner failed:\n{result.stderr.strip()}")
    output = Path(f"{stage}_arXiv")
    if not output.is_dir():
        raise RuntimeError("arxiv_latex_cleaner produced no output folder")
    return output


def _flatten(clean_out: Path, main_name: str) -> None:
    """Inline ``\\input``/``\\include`` with latexpand; drop leftover .tex files."""
    flat_name = f"{main_name}.flat"
    result = subprocess.run(
        ["latexpand", "--output", flat_name, main_name],
        cwd=clean_out,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    if result.returncode != 0:
        raise RuntimeError(f"latexpand failed:\n{result.stderr.strip()}")
    (clean_out / flat_name).replace(clean_out / main_name)
    for tex in clean_out.rglob("*.tex"):
        if tex.name != main_name:
            tex.unlink()
    for directory in sorted(
        (p for p in clean_out.rglob("*") if p.is_dir()),
        key=lambda p: len(p.parts),
        reverse=True,
    ):
        if not any(directory.iterdir()):
            directory.rmdir()


def _check_line_targets(main_path: Path, target: str) -> None:
    """Check the target's line-number policy on the flattened main .tex.

    Line numbers are never edited automatically: a non-conforming document
    is an error the user fixes at the source.
    """
    state = linenumbers.read_state(_read_tex(main_path)[0])
    if state.aastex:
        print(f"Document class: {state.document_class} (AASTeX)")
    if target == "aas":
        if not state.active:
            raise ValueError(
                "AAS submission requires line numbers: add the AASTeX 'linenumbers' "
                "class option (or \\linenumbers)"
            )
        print("Line numbers: active (required for AAS).")
        return
    if state.active:
        raise ValueError(
            "arXiv submission must not carry line numbers: remove the AASTeX "
            "'linenumbers' class option, the lineno package, or \\linenumbers "
            "in the source (submit does not edit line numbers automatically)"
        )
    if state.package:
        print("Line numbers: inactive (lineno package loaded but not activated).")
        return
    print("Line numbers: none.")


def _report_macros(main_path: Path, strip: bool) -> None:
    """Report unused macro definitions; strip them when *strip* is set."""
    text, encoding = _read_tex(main_path)
    report = scan_unused(text)
    if report.unparsed_heads:
        print(f"Unused macros: {report.unparsed_heads} definition head(s) unparsed, ignored")
    if report.csname_present:
        print("Unused macros: \\csname present, stripping disabled (dynamic names)")
    if not report.unused:
        print("Unused macro definitions: none.")
        return
    print(f"Unused macro definitions: {', '.join(report.unused)}")
    if strip and report.stripping_allowed:
        main_path.write_text(strip_unused(text, report.unused), encoding=encoding)
        print(f"Stripped {len(report.unused)} unused macro definition(s).")


def _final_checks(out_dir: Path, main_name: str) -> None:
    """Sanity-check the deliverable: one \\documentclass, size, no stray .bib."""
    text, _ = _read_tex(out_dir / main_name)
    count = len(re.findall(r"\\documentclass(?![A-Za-z])", text))
    if count != 1:
        raise RuntimeError(
            f"flattened {main_name} has {count} \\documentclass statements (expected 1)"
        )
    total = sum(p.stat().st_size for p in out_dir.rglob("*") if p.is_file())
    size_mb = total / 1024 / 1024
    warning = (
        "  WARNING: exceeds the 50 MB arXiv source limit" if total > ARXIV_SOURCE_LIMIT else ""
    )
    print(f"Output size: {size_mb:.1f} MB{warning}")
    for bib in out_dir.rglob("*.bib"):
        print(f"WARNING: {bib.relative_to(out_dir)} still present (arXiv builds from the .bbl)")


def _verify(
    project: Path,
    stage: Path,
    out_dir: Path,
    stem: str,
    method: Optional[tuple[tuple[CompileStep, ...], str]],
    *,
    keep_pdf: bool = False,
) -> None:
    """Three-way verify: original project vs staged copy vs processed output.

    Leg 1 (original vs staged copy) validates the compile method: the staged
    copy is a faithful copy of the project, so any text difference means the
    resolved compile method fails to reproduce the project's own build —
    or the project's existing PDF is stale. Leg 2 (staged copy vs output)
    validates the flatten + clean processing. The original project is never
    compiled by the pipeline: it enters only through its existing PDF,
    which the user's own build must have produced. *method* is the compile
    method the user wrote (steps and label), or None for the project's
    VSCode settings, else the default. With *keep_pdf*, the PDF compiled
    from the output stays in the output directory.
    """
    steps, description = resolve_compile_method(project, method)
    print(f"Verifying (compile method: {description}) ...")
    original_pdf = project / f"{stem}.pdf"
    if not original_pdf.exists():
        raise ValueError(
            f"no {stem}.pdf in the project: compile the project first — "
            "verification compares against the project's own build"
        )
    original_text = pdf_text(original_pdf)
    original_label = f"existing {stem}.pdf"
    stage_text = compile_and_extract(stage, stem, steps)
    output_text = compile_and_extract(out_dir, stem, steps)
    _drop_build_artifacts(out_dir, stem, keep_pdf=keep_pdf)
    if keep_pdf:
        print(f"Kept {stem}.pdf in the output directory (keep_pdf).")

    method_diff = diff_texts(original_text, stage_text)
    if method_diff is None:
        print("Verify (compile method): PASS — the staged copy reproduces the original build.")
    else:
        raise RuntimeError(
            "Verify (compile method): FAIL — compiling the staged copy does not match "
            f"the original ({original_label}).\n{method_diff}\n"
            "The original PDF may be stale: rebuild it in your editor and rerun."
        )
    processing_diff = diff_texts(stage_text, output_text)
    if processing_diff is None:
        print("Verify (processing): PASS — the flattened copy matches the staged copy.")
    else:
        raise RuntimeError(
            "Verify (processing): FAIL — the flattened copy differs from the staged copy."
            f"\n{processing_diff}"
        )


def _excluded_paths(project: Path, output: Path, config_file: Optional[Path]) -> set[Path]:
    """Project paths the staging copy and root detection must never see.

    Tool state that belongs to no submission: the project's configuration
    file — whether the run reads it or the one ``--config`` names —
    version-control metadata, the default ``submit/`` output root (it may
    hold older timestamped outputs) and, when the output sits inside the
    project, the output path itself.
    """
    excluded = {
        project / DEFAULT_SUBMIT_DIRNAME,
        project / GIT_DIRNAME,
        project / CONFIG_FILENAME,
    }
    if config_file is not None and project in config_file.parents:
        excluded.add(config_file)
    if project in output.parents:
        excluded.add(output)
    return excluded


def _stage_copy(project: Path, stage: Path, excluded: set[Path]) -> None:
    """Copy *project* to *stage*, skipping the excluded directories."""

    def ignore(directory: str, names: list[str]) -> list[str]:
        base = Path(directory)
        return [name for name in names if (base / name) in excluded]

    shutil.copytree(project, stage, ignore=ignore)


def _drop_build_artifacts(directory: Path, stem: str, *, keep_pdf: bool = False) -> None:
    """Delete the ``<stem>.*`` build artifacts (aux, log, pdf, ...) under *directory*.

    With *keep_pdf*, ``<stem>.pdf`` stays — the PDF compiled from the
    flattened output, which ``--keep-pdf`` asks to keep.
    """
    for artifact in directory.glob(f"{stem}.*"):
        if artifact.suffix in BUILD_ARTIFACT_SUFFIXES and not (
            keep_pdf and artifact.suffix == ".pdf"
        ):
            artifact.unlink()


def _build_pdf(
    project: Path, out_dir: Path, stem: str, method: Optional[tuple[tuple[CompileStep, ...], str]]
) -> None:
    """Compile the flattened output once, so that its PDF stays in the deliverable.

    The run without verification compiles nothing on its own; ``keep_pdf``
    then means one compile of the output with the resolved compile method —
    no comparison against the project's own build.
    """
    steps, description = resolve_compile_method(project, method)
    print(f"Building {stem}.pdf from the flattened copy (compile method: {description}) ...")
    compile_pdf(out_dir, stem, steps)
    _drop_build_artifacts(out_dir, stem, keep_pdf=True)
    print(f"Kept {stem}.pdf in the output directory (keep_pdf).")


def _uses_bibtex(stage: Path, main_name: str, stem: str) -> bool:
    """Whether the main file uses ``\\bibliography`` — then its ``.bbl`` must exist."""
    uses_bibtex = bool(re.search(r"\\bibliography\s*\{", _read_tex(stage / main_name)[0]))
    if uses_bibtex and not (stage / f"{stem}.bbl").exists():
        raise ValueError(
            f"no {stem}.bbl next to {main_name}: compile the project first — "
            "the submission ships the .bbl, not the .bib"
        )
    return uses_bibtex


def _clean_and_flatten(stage: Path, main_name: str) -> Path:
    """Run the cleaner on *stage* and latexpand its output; return the cleaned tree."""
    clean_out = _run_cleaner(stage)
    print(f"Flattening with latexpand ({main_name}) ...")
    _flatten(clean_out, main_name)
    return clean_out


def _select_files(
    stage: Path,
    clean_out: Path,
    main_name: str,
    uses_bibtex: bool,
    *,
    hold: Sequence[Pattern],
    ignore: Sequence[Pattern],
) -> None:
    """Reduce the cleaned tree to the shipping files; report what stayed behind."""
    plan = plan_retention(
        inventory(stage),
        main_name,
        _read_tex(clean_out / main_name)[0],
        uses_bibtex,
        read_file=lambda rel: _read_tex(stage / rel)[0],
        hold=hold,
        ignore=ignore,
    )
    apply_retention(stage, clean_out, plan)
    for line in describe(plan):
        print(line)


def _finish_copy(clean_out: Path, main_name: str, settings: RunSettings) -> None:
    """Run the in-copy steps after file selection: figures, line numbers, macros."""
    if settings.flatten_figures:
        for line in flatten_figures(clean_out, main_name):
            print(f"Figures: {line}")
    _check_line_targets(clean_out / main_name, settings.target)
    _report_macros(clean_out / main_name, settings.strip_unused_macros)


def _place_output(clean_out: Path, output: Path, project: Path, main_name: str) -> None:
    """Move the finished tree to *output*, replacing what sits there, and check it."""
    if output.exists():
        shutil.rmtree(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(str(clean_out), str(output))
    if project in output.parents:
        (output / ".gitignore").write_text("*\n", encoding="utf-8")
    _final_checks(output, main_name)


def _resolve_output(
    given: Optional[str], configured: Optional[str], project: Path, timestamp: str
) -> Path:
    """The output directory: ``-o`` (relative to the working directory), else the
    configuration file's ``output`` (relative to the project root, where the file
    lives), else the timestamped default."""
    if given is not None:
        return Path(given).resolve()
    if configured is not None:
        return (project / configured).resolve()
    return project / DEFAULT_SUBMIT_DIRNAME / timestamp


def _patterns(
    given: Optional[Sequence[str]],
    configured: Optional[Sequence[str]],
    source: Optional[Path],
    key: str,
) -> tuple[Pattern, ...]:
    """Patterns of the *key* list: the strings the flag gave, else the configuration file's."""
    if given is not None:
        return parse_patterns("\n".join(given), f"--{key}")
    if configured is not None:
        return parse_patterns("\n".join(configured), f"{source} [{SUBMIT_TABLE}].{key}")
    return ()


def _compile_method(
    given: Optional[Sequence[str]], configured: Optional[Sequence[str]], source: Optional[Path]
) -> Optional[tuple[tuple[CompileStep, ...], str]]:
    """The compile method the user wrote — its steps with the label naming their
    origin — or None when nothing was written and the project's own build is read."""
    if given is not None:
        return parse_compile_method(given, "--compile-method"), "--compile-method"
    if configured is not None:
        label = f"{source.name} [{SUBMIT_TABLE}].compile_method"
        return parse_compile_method(configured, label), label
    return None


_T = TypeVar("_T")


def _setting(given: Optional[_T], configured: Optional[_T], default: _T) -> _T:
    """One setting's value for the run: what the flag gave, else what the
    configuration file holds, else the default."""
    if given is not None:
        return given
    return default if configured is None else configured


def _resolve_settings(options: SubmitOptions, config: SubmitConfig) -> RunSettings:
    """The run's switches, each one resolved by ``_setting``."""
    return RunSettings(
        target=_setting(options.target, config.target, DEFAULT_TARGET),
        flatten_figures=_setting(options.flatten_figures, config.flatten_figures, False),
        strip_unused_macros=_setting(
            options.strip_unused_macros, config.strip_unused_macros, False
        ),
        verify=_setting(options.verify, config.verify, True),
        keep_pdf=_setting(options.keep_pdf, config.keep_pdf, False),
    )


def prepare_submission(project_dir: str, options: SubmitOptions = DEFAULT_OPTIONS) -> None:
    """Build the submission-ready copy of *project_dir*; see the module docstring."""
    project = Path(project_dir).resolve()
    if not project.is_dir():
        raise ValueError(f"project directory not found: {project_dir}")
    timestamp = time.strftime("%Y%m%d-%H%M%S")
    config_file = discover_config(project, options.config)
    config = load_config(config_file)
    output = _resolve_output(options.output_dir, config.output, project, timestamp)
    if output == project:
        raise ValueError("output directory must not be the project directory itself")
    excluded = _excluded_paths(project, output, config_file)
    main_name = Path(options.main_tex or config.main or find_main_tex(project, excluded)).name
    stem = Path(main_name).stem
    hold = _patterns(options.hold, config.hold, config_file, "hold")
    ignore = _patterns(options.ignore, config.ignore, config_file, "ignore")
    method = _compile_method(options.compile_method, config.compile_method, config_file)
    settings = _resolve_settings(options, config)

    with tempfile.TemporaryDirectory(prefix="tex_tool-submit-") as tmpdir:
        stage = Path(tmpdir) / "project"
        _stage_copy(project, stage, excluded)
        uses_bibtex = _uses_bibtex(stage, main_name, stem)
        _drop_build_artifacts(stage, stem)
        print(f"Running arxiv_latex_cleaner on a copy of {project} ...")
        clean_out = _clean_and_flatten(stage, main_name)
        _select_files(stage, clean_out, main_name, uses_bibtex, hold=hold, ignore=ignore)
        _finish_copy(clean_out, main_name, settings)
        _place_output(clean_out, output, project, main_name)
        if settings.verify:
            _verify(project, stage, output, stem, method, keep_pdf=settings.keep_pdf)
        elif settings.keep_pdf:
            _build_pdf(project, output, stem, method)

    print(f"Submission-ready copy: {output}")
    for path in sorted(p.relative_to(output).as_posix() for p in output.rglob("*")):
        print(f"  {path}")


def add_subparser(subparsers: argparse._SubParsersAction) -> None:
    """Register the ``submit run`` subcommand on the ``submit`` group's *subparsers*."""
    parser = subparsers.add_parser(COMMAND, help=COMMAND_HELP)
    parser.add_argument("project_dir", help="LaTeX project directory (never modified)")
    parser.add_argument(
        "--config",
        metavar="FILE",
        help="configuration file (default: <project>/tex_tool.toml when present; replaces it)",
    )
    parser.add_argument(
        "-o",
        "--output",
        help="output directory (default: the configuration file's output, else "
        "<project>/submit/<timestamp>, git-ignored)",
    )
    parser.add_argument(
        "--main",
        metavar="FILE",
        help="root .tex file name inside the project (replaces the configuration file's "
        "main; auto-detected when neither)",
    )
    parser.add_argument(
        "--target",
        choices=TARGETS,
        help="submission target (default: the configuration file's target, else arxiv): "
        "arxiv forbids line numbers, aas requires them",
    )
    parser.add_argument(
        "--flatten-figures",
        action=argparse.BooleanOptionalAction,
        help="move subdirectory figures to the output root and rewrite references "
        "(--no-flatten-figures keeps their directories; "
        "replaces the configuration file's flatten_figures)",
    )
    parser.add_argument(
        "--strip-unused-macros",
        action=argparse.BooleanOptionalAction,
        help="strip the reported unused macro definitions from the flattened file "
        "(--no-strip-unused-macros only reports them; "
        "replaces the configuration file's strip_unused_macros)",
    )
    parser.add_argument(
        "--compile-method",
        metavar="ARRAY",
        type=parse_array,
        help="compile method for this run: an array of command lines, one command per string, "
        "written as the configuration file's compile_method (replaces it; overrides the "
        ".vscode recipe; placeholders %%DOC%% %%DOCFILE%% %%DIR%% %%OUTDIR%% supported)",
    )
    parser.add_argument(
        "--hold",
        metavar="ARRAY",
        type=parse_array,
        help="hold list for this run: an array of patterns of project files that ship "
        'unconditionally, written as the configuration file\'s hold — ["orcid-ID.png", "*.bst"] '
        "(replaces it; quote the whole array for the shell)",
    )
    parser.add_argument(
        "--ignore",
        metavar="ARRAY",
        type=parse_array,
        help="ignore list for this run: an array of patterns of project files that never ship, "
        "written as the configuration file's ignore (replaces it)",
    )
    parser.add_argument(
        "--verify",
        action=argparse.BooleanOptionalAction,
        help="compile the staged copy and the flattened output and compare their text with "
        "the project's own PDF (--no-verify skips that check; "
        "replaces the configuration file's verify)",
    )
    parser.add_argument(
        "--keep-pdf",
        action=argparse.BooleanOptionalAction,
        help="keep <stem>.pdf, compiled from the flattened output, in the output directory "
        "(--no-keep-pdf leaves no PDF; replaces the configuration file's keep_pdf); "
        "without verification the output is compiled once for that purpose",
    )
    parser.set_defaults(func=run)


def run(args: argparse.Namespace) -> None:
    """Handle ``submit run``: build the submission-ready copy."""
    prepare_submission(
        args.project_dir,
        SubmitOptions(
            config=args.config,
            output_dir=args.output,
            main_tex=args.main,
            target=args.target,
            flatten_figures=args.flatten_figures,
            strip_unused_macros=args.strip_unused_macros,
            compile_method=args.compile_method,
            hold=args.hold,
            ignore=args.ignore,
            verify=args.verify,
            keep_pdf=args.keep_pdf,
        ),
    )

"""Prepare a flattened, submission-ready copy of a LaTeX project.

The original project is never modified — every step runs on a temp copy:

1. ``arxiv_latex_cleaner`` removes comments, drops unreferenced files and
   the ``.bib`` (arXiv runs no bibtex: for documents using
   ``\\bibliography`` the ``.bbl`` ships instead and must already exist
   next to the main file), and copies images at their original resolution.
2. ``latexpand`` flattens ``\\input``/``\\include`` into the single main
   ``.tex``; the leftover ``.tex`` files are deleted.
3. Subdirectory images no figure command of the flattened file resolves
   to are pruned (cargo from stale trees — old submission copies, figure
   staging directories); files at the output root stay.
4. With ``--flatten-figures``: subdirectory images move to the output root
   and ``\\includegraphics``/``\\graphicspath`` references are rewritten.
5. Target-specific line numbers: checked, never edited — ``arxiv`` refuses
   a document with line numbers active, ``aas`` refuses one without.
6. Unused macro definitions are reported (and optionally stripped).
7. Unless ``--no-verify``: a three-way compile comparison — the original
   project (through its existing ``<stem>.pdf``, which the user's own build
   must have produced — the pipeline never compiles the original), the
   staged copy, and the flattened output — with the compile method taken
   from ``--compile-method FILE`` when given, else the project's VSCode
   LaTeX Workshop settings when usable (default fallback: pdflatex twice).
   Original vs staged copy validates the method; staged copy vs output
   validates the processing.
"""

import argparse
from dataclasses import dataclass
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import time
from typing import Optional

from tex_tool.submit import linenumbers
from tex_tool.submit.figs import IMAGE_SUFFIXES, flatten_figures, unreferenced_images
from tex_tool.submit.macros import scan_unused, strip_unused
from tex_tool.submit.verify import (
    BUILD_ARTIFACT_SUFFIXES,
    compile_and_extract,
    diff_texts,
    pdf_text,
    resolve_compile_method,
)

COMMAND = "submit"
COMMAND_HELP = "Prepare a flattened, submission-ready copy of a LaTeX project"

DEFAULT_TARGET = "arxiv"
DEFAULT_SUBMIT_DIRNAME = "submit"
ARXIV_SOURCE_LIMIT = 50 * 1024 * 1024  # bytes; arXiv hard limit on source size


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


def _restore_root_images(stage: Path, clean_out: Path) -> None:
    """Re-copy root images the cleaner dropped; classes load them conditionally.

    ``arxiv_latex_cleaner`` drops images its reference scan cannot see;
    AASTeX loads ``orcid-ID.png`` (and ``CoFirstAuthor.png``) from the
    working directory only when an author carries the matching key — the
    exact blind spot, and the missing icon visibly changes the typeset
    author line. Root images of the original project therefore always
    ship, mirroring the pruning exemption for the output root.
    """
    for path in sorted(stage.iterdir()):
        if (
            path.is_file()
            and path.suffix.lower() in IMAGE_SUFFIXES
            and not (clean_out / path.name).exists()
        ):
            shutil.copy2(path, clean_out / path.name)
            print(f"Restored {path.name} (root image; classes may load it conditionally).")


def _prune_unreferenced(clean_out: Path, main_name: str) -> None:
    """Drop subdirectory images the flattened main file never references.

    Runs right after latexpand, when the single flattened file is the
    whole document: a subdirectory image no figure command resolves to is
    cargo from stale trees (old submission copies, figure staging
    directories) and must not ship — and would collide when
    ``--flatten-figures`` moves it to the root. Root files are exempt
    (``unreferenced_images`` never lists them).
    """
    _, encoding = _read_tex(clean_out / main_name)
    dropped = []
    for image in unreferenced_images(clean_out, main_name, encoding):
        dropped.append(image.relative_to(clean_out).as_posix())
        image.unlink()
    if not dropped:
        return
    counts: dict[str, int] = {}
    for rel in dropped:
        top = rel.split("/", 1)[0]
        counts[top] = counts.get(top, 0) + 1
    for top, count in sorted(counts.items()):
        print(
            f"Pruned {count} unreferenced image(s) under {top}/ "
            f"(no figure command of the flattened {main_name} resolves to them)."
        )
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


def _strip_linenos_in_tree(root: Path) -> None:
    """Apply the arXiv line-number strip to every .tex of the reference copy."""
    for tex in root.rglob("*.tex"):
        text, encoding = _read_tex(tex)
        stripped, _ = linenumbers.strip_linenos(text)
        if stripped != text:
            tex.write_text(stripped, encoding=encoding)


def _verify(
    project: Path, stage: Path, out_dir: Path, stem: str, method_file: Optional[Path]
) -> None:
    """Three-way verify: original project vs staged copy vs processed output.

    Leg 1 (original vs staged copy) validates the compile method: the staged
    copy is a faithful copy of the project, so any text difference means the
    resolved compile method fails to reproduce the project's own build —
    or the project's existing PDF is stale. Leg 2 (staged copy vs output)
    validates the flatten + clean processing. The original project is never
    compiled by the pipeline: it enters only through its existing PDF,
    which the user's own build must have produced. The method comes from
    *method_file* (``--compile-method``) when given, else the project's
    VSCode settings, else the default.
    """
    steps, method = resolve_compile_method(project, method_file)
    print(f"Verifying (compile method: {method}) ...")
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
    for artifact in out_dir.glob(f"{stem}.*"):
        if artifact.suffix in BUILD_ARTIFACT_SUFFIXES:
            artifact.unlink()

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


def _process_copy(
    clean_out: Path, main_name: str, target: str, flatten_figs: bool, strip_unused: bool
) -> None:
    """Run the in-copy processing steps on the cleaner output tree."""
    print(f"Flattening with latexpand ({main_name}) ...")
    _flatten(clean_out, main_name)
    _prune_unreferenced(clean_out, main_name)
    if flatten_figs:
        for line in flatten_figures(clean_out, main_name):
            print(f"Figures: {line}")
    _check_line_targets(clean_out / main_name, target)
    _report_macros(clean_out / main_name, strip_unused)


def _excluded_dirs(project: Path, output: Path) -> set[Path]:
    """Project paths the staging copy and root detection must never see.

    The default ``submit/`` output root (it may hold older timestamped
    outputs) and, when the output sits inside the project, the output path
    itself — neither belongs in a new submission copy.
    """
    excluded = {project / DEFAULT_SUBMIT_DIRNAME}
    if project in output.parents:
        excluded.add(output)
    return excluded


def _stage_copy(project: Path, stage: Path, excluded: set[Path]) -> None:
    """Copy *project* to *stage*, skipping the excluded directories."""

    def ignore(directory: str, names: list[str]) -> list[str]:
        base = Path(directory)
        return [name for name in names if (base / name) in excluded]

    shutil.copytree(project, stage, ignore=ignore)


@dataclass(frozen=True)
class SubmitOptions:
    """Everything ``submit`` does beyond locating the project."""

    output_dir: Optional[str] = None
    main_tex: Optional[str] = None
    target: str = DEFAULT_TARGET
    flatten_figures: bool = False
    strip_unused_macros: bool = False
    compile_method: Optional[str] = None
    verify: bool = True


DEFAULT_OPTIONS = SubmitOptions()


def prepare_submission(project_dir: str, options: SubmitOptions = DEFAULT_OPTIONS) -> None:
    """Build the submission-ready copy of *project_dir*; see the module docstring."""
    project = Path(project_dir).resolve()
    if not project.is_dir():
        raise ValueError(f"project directory not found: {project_dir}")
    timestamp = time.strftime("%Y%m%d-%H%M%S")
    output = (
        Path(options.output_dir).resolve()
        if options.output_dir
        else project / DEFAULT_SUBMIT_DIRNAME / timestamp
    )
    if output == project:
        raise ValueError("output directory must not be the project directory itself")
    excluded = _excluded_dirs(project, output)
    main_name = Path(options.main_tex or find_main_tex(project, excluded)).name
    stem = Path(main_name).stem

    with tempfile.TemporaryDirectory(prefix="tex_tool-submit-") as tmpdir:
        stage = Path(tmpdir) / "project"
        _stage_copy(project, stage, excluded)
        uses_bibtex = re.search(r"\\bibliography\s*\{", _read_tex(stage / main_name)[0])
        if uses_bibtex and not (stage / f"{stem}.bbl").exists():
            raise ValueError(
                f"no {stem}.bbl next to {main_name}: compile the project first — "
                "the submission ships the .bbl, not the .bib"
            )
        for artifact in stage.glob(f"{stem}.*"):
            if artifact.suffix in BUILD_ARTIFACT_SUFFIXES:
                artifact.unlink()

        print(f"Running arxiv_latex_cleaner on a copy of {project} ...")
        clean_out = _run_cleaner(stage)
        _restore_root_images(stage, clean_out)
        _process_copy(
            clean_out,
            main_name,
            options.target,
            options.flatten_figures,
            options.strip_unused_macros,
        )

        if output.exists():
            shutil.rmtree(output)
        output.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(clean_out), str(output))
        if project in output.parents:
            (output / ".gitignore").write_text("*\n", encoding="utf-8")
        _final_checks(output, main_name)
        if options.verify:
            _verify(
                project,
                stage,
                output,
                stem,
                Path(options.compile_method) if options.compile_method else None,
            )

    print(f"Submission-ready copy: {output}")
    for path in sorted(p.relative_to(output).as_posix() for p in output.rglob("*")):
        print(f"  {path}")


def add_subparser(subparsers: argparse._SubParsersAction) -> None:
    """Register the ``submit`` subcommand on *subparsers*."""
    parser = subparsers.add_parser(COMMAND, help=COMMAND_HELP)
    parser.add_argument("project_dir", help="LaTeX project directory (never modified)")
    parser.add_argument(
        "-o",
        "--output",
        help="output directory (default: <project>/submit/<timestamp>, git-ignored)",
    )
    parser.add_argument(
        "--main",
        metavar="FILE",
        help="root .tex file name inside the project (auto-detected when omitted)",
    )
    parser.add_argument(
        "--target",
        choices=("arxiv", "aas"),
        default=DEFAULT_TARGET,
        help="submission target: arxiv forbids line numbers, aas requires them",
    )
    parser.add_argument(
        "--flatten-figures",
        action="store_true",
        help="move subdirectory figures to the output root and rewrite references",
    )
    parser.add_argument(
        "--strip-unused-macros",
        action="store_true",
        help="strip the reported unused macro definitions from the flattened file",
    )
    parser.add_argument(
        "--compile-method",
        metavar="FILE",
        help="compile-method file, one command per line (overrides the .vscode recipe; "
        "placeholders %%DOC%% %%DOCFILE%% %%DIR%% %%OUTDIR%% supported)",
    )
    parser.add_argument(
        "--no-verify",
        action="store_true",
        help="skip the compile-and-compare check of the flattened output",
    )
    parser.set_defaults(func=run)


def run(args: argparse.Namespace) -> None:
    """Handle ``submit``: build the submission-ready copy."""
    prepare_submission(
        args.project_dir,
        SubmitOptions(
            output_dir=args.output,
            main_tex=args.main,
            target=args.target,
            flatten_figures=args.flatten_figures,
            strip_unused_macros=args.strip_unused_macros,
            compile_method=args.compile_method,
            verify=not args.no_verify,
        ),
    )

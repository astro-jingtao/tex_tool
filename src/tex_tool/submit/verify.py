"""Compile a LaTeX tree and compare PDFs by extracted text.

The compile method comes, by descending priority, from an explicit
``--compile-method`` file, the project's ``.tex-tool/compile-method.txt``
(both: one command per line), the project's VSCode
LaTeX Workshop configuration (limited support: the first recipe — or the
one named by ``latex-workshop.latex.recipe.default`` — translated tool by
tool, with the placeholders ``%DOC%``/``%DOCFILE%``/``%DIR%``/``%OUTDIR%``
substituted), or the default: pdflatex run twice. A VSCode configuration
the translator cannot handle falls back to the default; problems in a
compile-method file are errors. Bibliography steps (bibtex/biber) are skipped
on trees without a ``.bib`` — every tree in the comparison ships the
``.bbl`` instead.

The comparison is text-level: both PDFs go through ``pdftotext`` and the
word-token sequences must match. A byte/pixel comparison of two separately
compiled PDFs is dominated by timestamps and font embedding noise; the
word stream is the content the flatten + clean pipeline must preserve.
"""

from dataclasses import dataclass
import difflib
import json
from pathlib import Path
import re
import shlex
import subprocess
import tempfile
from typing import Optional

from tex_tool.submit.config import COMPILE_METHOD_FILENAME, CONFIG_DIRNAME

_PLACEHOLDER = re.compile(r"%([A-Z_]+)%")

# Tools that drive the whole build themselves (bibtex runs, reruns) — one
# round suffices. Explicit tool chains get two rounds to resolve refs.
_DRIVER_COMMANDS = {"latexmk"}
# Steps that only make sense on a tree carrying a .bib; skipped elsewhere.
_BIB_COMMANDS = {"bibtex", "biber"}

# Build artifacts that a fresh compile must not inherit (and that must not
# ship with the flattened output after verification compiles it).
BUILD_ARTIFACT_SUFFIXES = (
    ".aux",
    ".log",
    ".out",
    ".blg",
    ".fls",
    ".fdb_latexmk",
    ".synctex.gz",
    ".toc",
    ".lof",
    ".lot",
    ".spl",
    ".nav",
    ".snm",
    ".vrb",
    ".pdf",
)


@dataclass(frozen=True)
class CompileStep:
    """One command of a compile method, placeholders already substituted."""

    command: str
    args: tuple[str, ...]

    def describe(self) -> str:
        """Human-readable one-liner, e.g. ``pdflatex -pdf main.tex``."""
        return " ".join((self.command, *self.args))


DEFAULT_STEPS = (
    CompileStep("pdflatex", ("-interaction=nonstopmode", "-halt-on-error", "%DOC%.tex")),
)
DEFAULT_METHOD = "pdflatex x2 (default)"


def _load_jsonc(path: Path) -> Optional[dict]:
    """Parse settings.json tolerating // and /* */ comments; None on failure."""
    raw = path.read_text(encoding="utf-8", errors="replace")
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        stripped = re.sub(r"//[^\n]*", "", raw)
        stripped = re.sub(r"/\*.*?\*/", "", stripped, flags=re.DOTALL)
        try:
            data = json.loads(stripped)
        except json.JSONDecodeError:
            return None
    return data if isinstance(data, dict) else None


def _substitute_args(args: list) -> Optional[tuple[str, ...]]:
    """Resolve static placeholders; None leaves an unknown one.

    ``%DIR%``/``%OUTDIR%`` become ``.`` (every compile runs in the tree it
    compiles); ``%DOC%``/``%DOCFILE%`` stay for the run-time stem binding.
    """
    mapping = {"DIR": ".", "OUTDIR": "."}
    substituted = []
    for arg in args:
        if not isinstance(arg, str):
            return None

        def replace(match: re.Match) -> str:
            return mapping.get(match.group(1), match.group(0))

        new_arg = _PLACEHOLDER.sub(replace, arg)
        leftover = _PLACEHOLDER.findall(new_arg)
        if any(name not in ("DOC", "DOCFILE") for name in leftover):
            return None
        substituted.append(new_arg)
    return tuple(substituted)


def resolve_compile_recipe(project_dir: Path) -> tuple[tuple[CompileStep, ...], str]:
    """Compile method for *project_dir*: VSCode recipe when usable, else default.

    Returns the steps and a human-readable description of where they came
    from. Every configuration problem (missing/unparseable settings, exotic
    placeholders, dangling tool names) degrades to the default method.
    """
    settings = project_dir / ".vscode" / "settings.json"
    if settings.is_file():
        translated = _vscode_steps(_load_jsonc(settings))
        if translated:
            steps, name = translated
            return steps, f"{_describe(steps)} (VSCode recipe '{name}')"
        return DEFAULT_STEPS, f"{DEFAULT_METHOD}; .vscode settings not usable"
    return DEFAULT_STEPS, DEFAULT_METHOD


def parse_compile_method_file(path: Path) -> tuple[CompileStep, ...]:
    """Parse a compile-method file: one command per line.

    Each nonblank, noncomment line is split shell-style into command and
    arguments; the placeholders of the VSCode translation apply
    (``%DIR%``/``%OUTDIR%`` become ``.``, ``%DOC%``/``%DOCFILE%`` bind to
    the stem at run time). Every problem — missing file, no commands, an
    unknown placeholder — is an error: a compile-method file is user
    intent and never silently degrades to the default method.
    """
    if not path.is_file():
        raise ValueError(f"compile-method file not found: {path}")
    steps = []
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        parts = shlex.split(stripped)
        args = _substitute_args(parts[1:])
        if args is None:
            raise ValueError(
                f"compile-method file {path}, line {number}: unsupported placeholder "
                f"in {stripped!r} (supported: %DOC% %DOCFILE% %DIR% %OUTDIR%)"
            )
        steps.append(CompileStep(parts[0], args))
    if not steps:
        raise ValueError(f"compile-method file {path} contains no commands")
    return tuple(steps)


def resolve_compile_method(
    project_dir: Path, method_file: Optional[Path] = None
) -> tuple[tuple[CompileStep, ...], str]:
    """The verification compile method and its description, by descending priority.

    A *method_file* — the one ``--compile-method`` names, else
    ``.tex-tool/compile-method.txt`` when the project carries one, both
    located by the caller — wins over the project's VSCode settings, which
    in turn win over the default. The description names the source.
    """
    if method_file is None:
        return resolve_compile_recipe(project_dir)
    configured = project_dir / CONFIG_DIRNAME / COMPILE_METHOD_FILENAME
    label = (
        f"{CONFIG_DIRNAME}/{COMPILE_METHOD_FILENAME}"
        if method_file.resolve() == configured
        else f"--compile-method {method_file.name}"
    )
    steps = parse_compile_method_file(method_file)
    return steps, f"{_describe(steps)} ({label})"


def _pick_recipe(data: dict) -> Optional[tuple[dict, dict]]:
    """The recipe to use and the tool table; None when the shape is unusable.

    Honors ``latex-workshop.latex.recipe.default`` (a recipe name); the
    first recipe is the fallback, matching the extension.
    """
    tools = data.get("latex-workshop.latex.tools")
    recipes = data.get("latex-workshop.latex.recipes")
    if not isinstance(tools, list) or not isinstance(recipes, list) or not tools or not recipes:
        return None
    tools_by_name = {t.get("name"): t for t in tools if isinstance(t, dict) and t.get("name")}
    default_name = data.get("latex-workshop.latex.recipe.default")
    recipe = next(
        (r for r in recipes if isinstance(r, dict) and r.get("name") == default_name),
        next((r for r in recipes if isinstance(r, dict)), None),
    )
    if not recipe:
        return None
    return recipe, tools_by_name


def _vscode_steps(data: Optional[dict]) -> Optional[tuple[tuple[CompileStep, ...], str]]:
    """Translate the LaTeX Workshop recipe of *data*; None when impossible."""
    picked = _pick_recipe(data) if data else None
    if not picked:
        return None
    recipe, tools_by_name = picked
    steps = []
    for tool_name in recipe.get("tools") or []:
        tool = tools_by_name.get(tool_name)
        if not tool or not isinstance(tool.get("command"), str):
            return None
        args = _substitute_args(tool.get("args") or [])
        if args is None:
            return None
        steps.append(CompileStep(tool["command"], args))
    if not steps:
        return None
    return tuple(steps), recipe.get("name", "")


def _describe(steps: tuple[CompileStep, ...]) -> str:
    """One line naming every distinct step of the method."""
    return " -> ".join(dict.fromkeys(step.describe() for step in steps))


def _run_steps(dir_path: Path, stem: str, steps: tuple[CompileStep, ...]) -> None:
    """Run the compile steps in *dir_path*; bib steps skip on bbl-only trees."""
    has_bib = any(dir_path.rglob("*.bib"))
    for step in steps:
        if step.command in _BIB_COMMANDS and not has_bib:
            continue
        args = [arg.replace("%DOC%", stem).replace("%DOCFILE%", stem) for arg in step.args]
        result = subprocess.run(
            [step.command, *args],
            cwd=dir_path,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
        if result.returncode != 0:
            tail = "\n".join((result.stdout + result.stderr).splitlines()[-15:])
            raise RuntimeError(f"{step.command} failed (rc={result.returncode}):\n{tail}")


def compile_pdf(
    dir_path: Path,
    main_stem: str,
    steps: tuple[CompileStep, ...] = DEFAULT_STEPS,
) -> Path:
    """Compile *main_stem*.tex in *dir_path* with *steps*; return the PDF path.

    Inherited build artifacts are removed first, so every compile starts
    fresh; driver-based chains (latexmk) run once, explicit tool chains
    twice so cross-references resolve. A zero-page run (rc 0 but no
    output — the aastex631 invalid-ORCID path fails this way) is an
    error, not success.
    """
    for artifact in dir_path.glob(f"{main_stem}.*"):
        if artifact.suffix in BUILD_ARTIFACT_SUFFIXES:
            artifact.unlink()
    rounds = 1 if any(step.command in _DRIVER_COMMANDS for step in steps) else 2
    for _ in range(rounds):
        _run_steps(dir_path, main_stem, steps)
    pdf = dir_path / f"{main_stem}.pdf"
    if not pdf.exists() or pdf.stat().st_size == 0:
        raise RuntimeError(f"compile of {main_stem}.tex produced no PDF")
    return pdf


def pdf_text(pdf: Path) -> str:
    """Extract a PDF's text with pdftotext (word stream, no layout)."""
    with tempfile.TemporaryDirectory() as tmpdir:
        txt = Path(tmpdir) / "out.txt"
        result = subprocess.run(
            ["pdftotext", str(pdf), str(txt)],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
        if result.returncode != 0:
            raise RuntimeError(f"pdftotext failed on {pdf}: {result.stderr.strip()}")
        return txt.read_text(encoding="utf-8", errors="replace")


def compile_and_extract(
    dir_path: Path,
    main_stem: str,
    steps: tuple[CompileStep, ...] = DEFAULT_STEPS,
) -> str:
    """Compile a tree with *steps* and return its PDF's word text."""
    return pdf_text(compile_pdf(dir_path, main_stem, steps))


def diff_texts(reference: str, candidate: str) -> Optional[str]:
    """Compare two extracted texts by word tokens; None when identical."""
    ref_words = reference.split()
    cand_words = candidate.split()
    if ref_words == cand_words:
        return None
    diff_lines = list(difflib.unified_diff(ref_words, cand_words, lineterm="", n=0))
    excerpt = "\n".join(diff_lines[:40])
    return (
        f"word counts: reference={len(ref_words)} candidate={len(cand_words)}\n"
        f"first differing tokens:\n{excerpt}"
    )

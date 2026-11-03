"""Compile a LaTeX tree with pdflatex and compare PDFs by extracted text.

The comparison is text-level: both PDFs go through ``pdftotext`` and the
word-token sequences must match. A byte/pixel comparison of two separately
compiled PDFs is dominated by timestamps and font embedding noise; the
word stream is the content the flatten + clean pipeline must preserve.
"""

import difflib
from pathlib import Path
import re
import subprocess
import tempfile
from typing import Optional

_OUTPUT_LINE = re.compile(r"Output written on .*?\((\d+) pages?")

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


def _pdflatex(dir_path: Path, main_stem: str) -> str:
    """Run pdflatex once on *main_stem*.tex in *dir_path*; return its stdout."""
    result = subprocess.run(
        ["pdflatex", "-interaction=nonstopmode", "-halt-on-error", f"{main_stem}.tex"],
        cwd=dir_path,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    if result.returncode != 0:
        tail = "\n".join(result.stdout.splitlines()[-15:])
        raise RuntimeError(f"pdflatex failed on {main_stem}.tex (rc={result.returncode}):\n{tail}")
    return result.stdout


def fresh_compile(dir_path: Path, main_stem: str) -> Path:
    """Compile *main_stem*.tex from a clean state; two passes resolve refs.

    Returns the PDF path. A zero-page run (rc 0 but no output — the
    aastex631 invalid-ORCID path fails this way) is an error, not success.
    """
    for artifact in dir_path.glob(f"{main_stem}.*"):
        if artifact.suffix in BUILD_ARTIFACT_SUFFIXES:
            artifact.unlink()
    pages = 0
    for _ in range(2):
        stdout = _pdflatex(dir_path, main_stem)
        match = _OUTPUT_LINE.search(stdout)
        pages = int(match.group(1)) if match else 0
    pdf = dir_path / f"{main_stem}.pdf"
    if pages < 1 or not pdf.exists() or pdf.stat().st_size == 0:
        raise RuntimeError(f"compile of {main_stem}.tex produced no PDF pages")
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


def compile_and_extract(dir_path: Path, main_stem: str) -> str:
    """Fresh-compile a tree and return its PDF's word text."""
    return pdf_text(fresh_compile(dir_path, main_stem))


def diff_texts(reference: str, candidate: str) -> Optional[str]:
    """Compare two extracted texts by word tokens; None when identical."""
    ref_words = reference.split()
    cand_words = candidate.split()
    if ref_words == cand_words:
        return None
    diff_lines = list(difflib.unified_diff(ref_words, cand_words, lineterm="", n=0))
    excerpt = "\n".join(diff_lines[:40])
    return (
        f"word counts: reference={len(ref_words)} flattened={len(cand_words)}\n"
        f"first differing tokens:\n{excerpt}"
    )

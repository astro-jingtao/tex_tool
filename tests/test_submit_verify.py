"""Tests for the compile-and-compare verification step (pdflatex/pdftotext faked)."""

from pathlib import Path
from subprocess import CompletedProcess

import pytest

from tex_tool.submit.verify import diff_texts, fresh_compile, pdf_text


class TestFreshCompile:
    def test_two_passes_and_artifact_cleanup(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        (tmp_path / "main.aux").write_text("stale")
        (tmp_path / "main.pdf").write_bytes(b"stale")
        passes = []

        def fake_pdflatex(dir_path: Path, main_stem: str) -> str:
            passes.append(main_stem)
            (dir_path / f"{main_stem}.pdf").write_bytes(b"%PDF-fresh")
            return "Output written on main.pdf (2 pages, 12345 bytes)."

        monkeypatch.setattr("tex_tool.submit.verify._pdflatex", fake_pdflatex)

        pdf = fresh_compile(tmp_path, "main")

        assert pdf == tmp_path / "main.pdf"
        assert len(passes) == 2
        assert pdf.read_bytes() == b"%PDF-fresh"

    def test_zero_page_run_is_an_error(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(
            "tex_tool.submit.verify._pdflatex", lambda *_args: "No pages of output."
        )

        with pytest.raises(RuntimeError, match="no PDF pages"):
            fresh_compile(tmp_path, "main")

    def test_failed_run_reports_tail(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        def fake_pdflatex(dir_path: Path, main_stem: str) -> str:
            (dir_path / f"{main_stem}.log").write_text("boom")
            raise RuntimeError("pdflatex failed on main.tex (rc=1):\n! LaTeX Error: boom")

        monkeypatch.setattr("tex_tool.submit.verify._pdflatex", fake_pdflatex)

        with pytest.raises(RuntimeError, match="LaTeX Error: boom"):
            fresh_compile(tmp_path, "main")


class TestPdfText:
    def test_extracts_via_pdftotext(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        seen = {}

        def fake_run(cmd: list[str], **kwargs: str):
            seen["pdf"] = Path(cmd[1])
            Path(cmd[2]).write_text("extracted words\n", encoding="utf-8")
            return CompletedProcess(cmd, 0, "", "")

        monkeypatch.setattr("tex_tool.submit.verify.subprocess.run", fake_run)
        pdf = tmp_path / "doc.pdf"
        pdf.write_bytes(b"%PDF")

        assert pdf_text(pdf) == "extracted words\n"
        assert seen["pdf"] == pdf


class TestDiffTexts:
    def test_identical_word_streams_pass(self) -> None:
        assert diff_texts("a b  c\n", "a\nb c") is None

    def test_difference_reports_counts_and_tokens(self) -> None:
        difference = diff_texts("one two three", "one TWO three four")
        assert "reference=3 flattened=4" in difference
        assert "-two" in difference
        assert "+TWO" in difference
        assert "+four" in difference

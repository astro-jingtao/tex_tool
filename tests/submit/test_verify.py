"""Tests for compile-method resolution and the compile-and-compare step (external CLIs faked)."""

from pathlib import Path
from subprocess import CompletedProcess

import pytest

from tex_tool.submit.verify import (
    DEFAULT_STEPS,
    CompileStep,
    compile_pdf,
    diff_texts,
    parse_compile_method,
    parse_compile_method_file,
    pdf_text,
    resolve_compile_method,
    resolve_compile_recipe,
)


def write_settings(project: Path, body: str) -> None:
    (project / ".vscode").mkdir(exist_ok=True)
    (project / ".vscode" / "settings.json").write_text(body, encoding="utf-8")


LATEXMK_SETTINGS = """{
    "latex-workshop.latex.tools": [
        {
            "name": "latexmk",
            "command": "latexmk",
            "args": [
                "-synctex=1",
                "-interaction=nonstopmode",
                "-file-line-error",
                "-pdf",
                "-outdir=%OUTDIR%",
                "%DOC%"
            ]
        }
    ],
    "latex-workshop.latex.recipes": [
        {"name": "latexmk", "tools": ["latexmk"]}
    ]
}
"""


class TestResolveCompileRecipe:
    def test_no_settings_gives_default(self, tmp_path: Path) -> None:
        steps, method = resolve_compile_recipe(tmp_path)
        assert steps == DEFAULT_STEPS
        assert method == "pdflatex x2 (default)"

    def test_latexmk_recipe_is_translated(self, tmp_path: Path) -> None:
        write_settings(tmp_path, LATEXMK_SETTINGS)
        steps, method = resolve_compile_recipe(tmp_path)
        assert steps == (
            CompileStep(
                "latexmk",
                (
                    "-synctex=1",
                    "-interaction=nonstopmode",
                    "-file-line-error",
                    "-pdf",
                    "-outdir=.",
                    "%DOC%",
                ),
            ),
        )
        assert "latexmk" in method
        assert "VSCode recipe 'latexmk'" in method

    def test_tool_chain_with_placeholders(self, tmp_path: Path) -> None:
        write_settings(
            tmp_path,
            """{
    "latex-workshop.latex.tools": [
        {"name": "pdflatex", "command": "pdflatex",
         "args": ["%DOC%", "-shell-escape"]},
        {"name": "bibtex", "command": "bibtex", "args": ["%DOCFILE%"]}
    ],
    "latex-workshop.latex.recipes": [
        {"name": "full", "tools": ["pdflatex", "bibtex", "pdflatex"]}
    ]
}""",
        )
        steps, _ = resolve_compile_recipe(tmp_path)
        assert [step.command for step in steps] == ["pdflatex", "bibtex", "pdflatex"]
        assert steps[0].args == ("%DOC%", "-shell-escape")

    def test_default_recipe_setting_selects_by_name(self, tmp_path: Path) -> None:
        write_settings(
            tmp_path,
            """{
    "latex-workshop.latex.tools": [
        {"name": "pdflatex", "command": "xelatex", "args": ["%DOC%"]},
        {"name": "other", "command": "lualatex", "args": ["%DOC%"]}
    ],
    "latex-workshop.latex.recipes": [
        {"name": "first", "tools": ["pdflatex"]},
        {"name": "second", "tools": ["other"]}
    ],
    "latex-workshop.latex.recipe.default": "second"
}""",
        )
        steps, method = resolve_compile_recipe(tmp_path)
        assert steps[0].command == "lualatex"
        assert "second" in method

    def test_jsonc_comments_are_tolerated(self, tmp_path: Path) -> None:
        write_settings(
            tmp_path,
            """{
    // LaTeX Workshop config
    "latex-workshop.latex.tools": [
        {"name": "pdflatex", "command": "xelatex", "args": ["%DOC%"]} /* engine */
    ],
    "latex-workshop.latex.recipes": [{"name": "x", "tools": ["pdflatex"]}]
}""",
        )
        steps, _ = resolve_compile_recipe(tmp_path)
        assert steps[0].command == "xelatex"

    def test_unknown_placeholder_falls_back(self, tmp_path: Path) -> None:
        write_settings(
            tmp_path,
            """{
    "latex-workshop.latex.tools": [
        {"name": "pdflatex", "command": "pdflatex", "args": ["%TMPDIR%/%DOC%"]}
    ],
    "latex-workshop.latex.recipes": [{"name": "x", "tools": ["pdflatex"]}]
}""",
        )
        steps, method = resolve_compile_recipe(tmp_path)
        assert steps == DEFAULT_STEPS
        assert "not usable" in method

    def test_broken_json_falls_back(self, tmp_path: Path) -> None:
        write_settings(tmp_path, "{ not json at all ,,")
        steps, method = resolve_compile_recipe(tmp_path)
        assert steps == DEFAULT_STEPS
        assert "not usable" in method

    def test_dangling_tool_name_falls_back(self, tmp_path: Path) -> None:
        write_settings(
            tmp_path,
            """{
    "latex-workshop.latex.tools": [
        {"name": "pdflatex", "command": "pdflatex", "args": ["%DOC%"]}
    ],
    "latex-workshop.latex.recipes": [{"name": "x", "tools": ["missing", "pdflatex"]}]
}""",
        )
        assert resolve_compile_recipe(tmp_path)[0] == DEFAULT_STEPS


class TestParseCompileMethod:
    def test_parses_commands_placeholders_and_comments(self, tmp_path: Path) -> None:
        method = tmp_path / "build.txt"
        method.write_text(
            "# one command per line\n"
            "\n"
            "latexmk -pdf -outdir=%OUTDIR% %DOC%\n"
            'pdflatex -interaction=nonstopmode -note="two words" %DOC%.tex\n',
            encoding="utf-8",
        )

        steps = parse_compile_method_file(method)

        assert steps == (
            CompileStep("latexmk", ("-pdf", "-outdir=.", "%DOC%")),
            CompileStep("pdflatex", ("-interaction=nonstopmode", "-note=two words", "%DOC%.tex")),
        )

    def test_command_lines_come_from_a_file_or_from_the_configuration(self) -> None:
        # the configuration file's compile_method is an array of the same lines
        lines = ["latexmk -pdf %DOC%", "", "# a comment"]

        assert parse_compile_method(lines, "tex_tool.toml [submit].compile_method") == (
            CompileStep("latexmk", ("-pdf", "%DOC%")),
        )

    def test_missing_file_is_an_error(self, tmp_path: Path) -> None:
        with pytest.raises(ValueError, match="not found"):
            parse_compile_method_file(tmp_path / "absent.txt")

    def test_unknown_placeholder_is_an_error(self, tmp_path: Path) -> None:
        method = tmp_path / "build.txt"
        method.write_text("pdflatex %DOC%\npdflatex %RELATIVE_DOC%\n", encoding="utf-8")

        with pytest.raises(ValueError, match=r"line 2.*%RELATIVE_DOC%"):
            parse_compile_method_file(method)

    def test_file_without_commands_is_an_error(self, tmp_path: Path) -> None:
        method = tmp_path / "build.txt"
        method.write_text("# only comments\n\n", encoding="utf-8")

        with pytest.raises(ValueError, match="contains no commands"):
            parse_compile_method_file(method)

    def test_an_empty_array_is_an_error_naming_its_source(self) -> None:
        with pytest.raises(
            ValueError, match=r"^tex_tool\.toml \[submit\]\.compile_method contains no"
        ):
            parse_compile_method([], "tex_tool.toml [submit].compile_method")


class TestResolveCompileMethod:
    def test_the_written_method_beats_the_vscode_recipe(self, tmp_path: Path) -> None:
        write_settings(tmp_path, LATEXMK_SETTINGS)
        written = ((CompileStep("xelatex", ("%DOC%.tex",)),), "--compile-method mine.txt")

        steps, description = resolve_compile_method(tmp_path, written)

        assert steps == (CompileStep("xelatex", ("%DOC%.tex",)),)
        assert description == "xelatex %DOC%.tex (--compile-method mine.txt)"

    def test_without_a_written_method_the_vscode_recipe_applies(self, tmp_path: Path) -> None:
        write_settings(tmp_path, LATEXMK_SETTINGS)

        assert resolve_compile_method(tmp_path)[0][0].command == "latexmk"

    def test_the_configuration_file_is_named_as_the_source(self, tmp_path: Path) -> None:
        write_settings(tmp_path, LATEXMK_SETTINGS)
        written = (
            (CompileStep("lualatex", ("%DOC%.tex",)),),
            "tex_tool.toml [submit].compile_method",
        )

        _, description = resolve_compile_method(tmp_path, written)

        assert description == "lualatex %DOC%.tex (tex_tool.toml [submit].compile_method)"


class TestCompilePdf:
    def test_explicit_chain_runs_two_rounds_and_cleans(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        (tmp_path / "main.aux").write_text("stale")
        (tmp_path / "main.pdf").write_bytes(b"stale")
        runs = []

        def fake_run(cmd: list[str], **kwargs: str):
            runs.append(cmd[0])
            (tmp_path / "main.pdf").write_bytes(b"%PDF-fresh")
            return CompletedProcess(cmd, 0, "", "")

        monkeypatch.setattr("tex_tool.submit.verify.subprocess.run", fake_run)
        steps = (CompileStep("pdflatex", ("main.tex",)),)

        pdf = compile_pdf(tmp_path, "main", steps)

        assert pdf.read_bytes() == b"%PDF-fresh"
        assert runs == ["pdflatex", "pdflatex"]
        assert not (tmp_path / "main.aux").exists()

    def test_driver_chain_runs_once(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        runs = []

        def fake_run(cmd: list[str], **kwargs: str):
            runs.append(cmd[0])
            (tmp_path / "main.pdf").write_bytes(b"%PDF-fresh")
            return CompletedProcess(cmd, 0, "", "")

        monkeypatch.setattr("tex_tool.submit.verify.subprocess.run", fake_run)
        steps = (CompileStep("latexmk", ("-pdf", "main")),)

        compile_pdf(tmp_path, "main", steps)

        assert runs == ["latexmk"]

    def test_bib_step_skipped_without_bib(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        runs = []

        def fake_run(cmd: list[str], **kwargs: str):
            runs.append(cmd[0])
            (tmp_path / "main.pdf").write_bytes(b"%PDF-fresh")
            return CompletedProcess(cmd, 0, "", "")

        monkeypatch.setattr("tex_tool.submit.verify.subprocess.run", fake_run)
        steps = (
            CompileStep("pdflatex", ("main.tex",)),
            CompileStep("bibtex", ("main",)),
            CompileStep("pdflatex", ("main.tex",)),
        )

        compile_pdf(tmp_path, "main", steps)

        assert "bibtex" not in runs
        (tmp_path / "refs.bib").write_text("x", encoding="utf-8")
        runs.clear()
        compile_pdf(tmp_path, "main", steps)
        assert "bibtex" in runs

    def test_clean_mode_removes_inherited_artifacts(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        (tmp_path / "main.aux").write_text("stale")

        monkeypatch.setattr(
            "tex_tool.submit.verify.subprocess.run",
            lambda cmd, **kw: (
                (tmp_path / "main.pdf").write_bytes(b"%PDF"),
                CompletedProcess(cmd, 0, "", ""),
            )[1],
        )

        compile_pdf(tmp_path, "main", (CompileStep("latexmk", ("-pdf", "main")),))

        assert not (tmp_path / "main.aux").exists()

    def test_failed_run_reports_tail(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(
            "tex_tool.submit.verify.subprocess.run",
            lambda cmd, **kw: CompletedProcess(cmd, 1, "! LaTeX Error: boom\nline2", ""),
        )

        with pytest.raises(RuntimeError, match="LaTeX Error: boom"):
            compile_pdf(tmp_path, "main")

    def test_no_pdf_is_an_error(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(
            "tex_tool.submit.verify.subprocess.run",
            lambda cmd, **kw: CompletedProcess(cmd, 0, "no output", ""),
        )

        with pytest.raises(RuntimeError, match="produced no PDF"):
            compile_pdf(tmp_path, "main")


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
        assert "reference=3 candidate=4" in difference
        assert "-two" in difference
        assert "+TWO" in difference
        assert "+four" in difference

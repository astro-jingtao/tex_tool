"""Tests for the submit pipeline with the external CLIs faked."""

from pathlib import Path
import shutil
import subprocess as real_subprocess

import pytest

from tex_tool.cli import main
from tex_tool.submit.prepare import SubmitOptions, find_main_tex, prepare_submission

MAIN_TEX = (
    "\\documentclass[linenumbers]{aastex701}\n"
    "% TODO secret note\n"
    "\\newcommand{\\unused}{X}\n"
    "\\newcommand{\\keepme}{K}\n"
    "\\usepackage{graphicx}\n"
    "\\begin{document}\n"
    "\\input{sec/intro}\n"
    "\\keepme\n"
    "\\includegraphics{figs/fig1.pdf}\n"
    "\\bibliography{refs}\n"
    "\\end{document}\n"
)


def make_project(tmp_path: Path, *, lineno: bool = True) -> Path:
    """A miniature AASTeX-style project tree (compilability not required here)."""
    project = tmp_path / "paper"
    (project / "sec").mkdir(parents=True)
    (project / "figs").mkdir()
    head = MAIN_TEX if lineno else MAIN_TEX.replace("[linenumbers]", "", 1)
    (project / "main.tex").write_text(head, encoding="utf-8")
    (project / "sec" / "intro.tex").write_text("Intro content.\n", encoding="utf-8")
    (project / "figs" / "fig1.pdf").write_bytes(b"%PDF-fake-original")
    (project / "refs.bib").write_text(
        "@article{doe2020,\n author = {Doe, J.},\n title = {Probe},\n year = {2020},\n}\n",
        encoding="utf-8",
    )
    (project / "main.bbl").write_text(
        "\\begin{thebibliography}{1}\n\\bibitem{doe2020} Doe.\\end{thebibliography}\n",
        encoding="utf-8",
    )
    (project / "main.pdf").write_bytes(b"stale build artifact")
    (project / "draft_notes.tex").write_text("% scratch, never referenced\n", encoding="utf-8")
    return project


class FakeExternals:
    """Fakes arxiv_latex_cleaner (comment strip, .bib drop) and latexpand."""

    def run(self, cmd: list[str], **kwargs: str) -> real_subprocess.CompletedProcess:
        if cmd[0] == "arxiv_latex_cleaner":
            stage = Path(cmd[1])
            out = Path(f"{stage}_arXiv")
            out.mkdir()
            for child in sorted(stage.iterdir()):
                if child.is_dir():
                    shutil.copytree(child, out / child.name)
            for name in ("main.tex", "main.bbl", "draft_notes.tex"):
                if (stage / name).exists():
                    shutil.copy2(stage / name, out / name)
            text = (
                (out / "main.tex").read_text(encoding="utf-8").replace("% TODO secret note\n", "")
            )
            (out / "main.tex").write_text(text, encoding="utf-8")
            return real_subprocess.CompletedProcess(cmd, 0, "", "")
        if cmd[0] == "latexpand":
            cwd = Path(kwargs["cwd"])
            main_text = (cwd / "main.tex").read_text(encoding="utf-8")
            intro = (cwd / "sec" / "intro.tex").read_text(encoding="utf-8")
            flat = main_text.replace("\\input{sec/intro}", intro)
            (cwd / cmd[cmd.index("--output") + 1]).write_text(flat, encoding="utf-8")
            return real_subprocess.CompletedProcess(cmd, 0, "", "")
        raise AssertionError(f"unexpected external call: {cmd}")


@pytest.fixture
def fake_externals(monkeypatch: pytest.MonkeyPatch) -> FakeExternals:
    fake = FakeExternals()
    monkeypatch.setattr("tex_tool.submit.prepare.subprocess.run", fake.run)
    return fake


class TestPrepare:
    def test_arxiv_pipeline(
        self, tmp_path: Path, fake_externals: FakeExternals, capsys: pytest.CaptureFixture
    ) -> None:
        project = make_project(tmp_path, lineno=False)
        before = {
            p.relative_to(project).as_posix(): (p.read_bytes() if p.is_file() else None)
            for p in project.rglob("*")
        }
        out = tmp_path / "paper_submit"

        prepare_submission(str(project), SubmitOptions(output_dir=str(out), verify=False))

        assert sorted(p.relative_to(out).as_posix() for p in out.rglob("*")) == [
            "figs",
            "figs/fig1.pdf",
            "main.bbl",
            "main.tex",
        ]
        flat = (out / "main.tex").read_text(encoding="utf-8")
        assert "TODO" not in flat
        assert "Intro content." in flat
        assert "\\input{" not in flat
        assert "linenumbers" not in flat
        assert "\\bibliography{refs}" in flat
        assert (out / "figs" / "fig1.pdf").read_bytes() == b"%PDF-fake-original"
        captured = capsys.readouterr()
        assert "Unused macro definitions: unused" in captured.out
        assert "Line numbers: none." in captured.out

        after = {
            p.relative_to(project).as_posix(): (p.read_bytes() if p.is_file() else None)
            for p in project.rglob("*")
        }
        assert after == before

    def test_flatten_figures(self, tmp_path: Path, fake_externals: FakeExternals) -> None:
        project = make_project(tmp_path, lineno=False)
        out = tmp_path / "o"

        prepare_submission(
            str(project), SubmitOptions(output_dir=str(out), flatten_figures=True, verify=False)
        )

        assert (out / "fig1.pdf").read_bytes() == b"%PDF-fake-original"
        assert not (out / "figs").exists()
        flat = (out / "main.tex").read_text(encoding="utf-8")
        assert "\\includegraphics{fig1.pdf}" in flat

    def test_arxiv_refuses_active_line_numbers(
        self, tmp_path: Path, fake_externals: FakeExternals
    ) -> None:
        project = make_project(tmp_path, lineno=True)

        with pytest.raises(ValueError, match="must not carry line numbers"):
            prepare_submission(
                str(project), SubmitOptions(output_dir=str(tmp_path / "o"), verify=False)
            )

    def test_strip_unused_macros(self, tmp_path: Path, fake_externals: FakeExternals) -> None:
        project = make_project(tmp_path, lineno=False)
        out = tmp_path / "paper_submit"

        prepare_submission(
            str(project), SubmitOptions(output_dir=str(out), strip_unused_macros=True, verify=False)
        )

        flat = (out / "main.tex").read_text(encoding="utf-8")
        assert "\\newcommand{\\unused}{X}" not in flat
        assert "\\newcommand{\\keepme}{K}" in flat

    def test_unreferenced_subdir_images_are_pruned(
        self, tmp_path: Path, fake_externals: FakeExternals, capsys: pytest.CaptureFixture
    ) -> None:
        project = make_project(tmp_path, lineno=False)
        (project / "old_submit").mkdir()
        (project / "old_submit" / "fig1.pdf").write_bytes(b"%PDF-copy")  # stale tree copy
        (project / "old_submit" / "extra.pdf").write_bytes(b"%PDF-extra")
        (project / "figs" / "unrelated.pdf").write_bytes(b"%PDF-unrel")
        out = tmp_path / "o"

        prepare_submission(
            str(project), SubmitOptions(output_dir=str(out), flatten_figures=True, verify=False)
        )

        # only figures/fig1.pdf is referenced (explicit path in main.tex)
        assert (out / "fig1.pdf").read_bytes() == b"%PDF-fake-original"
        assert not (out / "extra.pdf").exists()
        assert not (out / "unrelated.pdf").exists()
        assert not (out / "old_submit").exists()  # emptied directory removed
        assert "Pruned 2 unreferenced image(s) under old_submit/" in capsys.readouterr().out

    def test_bare_graphicspath_reference_keeps_subdir_image(
        self, tmp_path: Path, fake_externals: FakeExternals
    ) -> None:
        # the real-paper shape: images in figures/, referenced by bare name
        project = make_project(tmp_path, lineno=False)
        (project / "main.tex").write_text(
            (project / "main.tex")
            .read_text(encoding="utf-8")
            .replace(
                "\\includegraphics{figs/fig1.pdf}",
                "\\graphicspath{{figs/}}\n\\includegraphics{fig1}",
            ),
            encoding="utf-8",
        )
        out = tmp_path / "o"

        prepare_submission(
            str(project), SubmitOptions(output_dir=str(out), flatten_figures=True, verify=False)
        )

        assert (out / "fig1.pdf").read_bytes() == b"%PDF-fake-original"

    def test_root_images_survive_cleaner_and_pruning(
        self, tmp_path: Path, fake_externals: FakeExternals
    ) -> None:
        # classes load root files conditionally (AASTeX's orcid-ID.png):
        # the cleaner drops them (its scan cannot see the class), the
        # pipeline restores them, and pruning never touches the root
        project = make_project(tmp_path, lineno=False)
        (project / "orcid-ID.png").write_bytes(b"PNG")
        out = tmp_path / "o"

        prepare_submission(str(project), SubmitOptions(output_dir=str(out), verify=False))

        assert (out / "orcid-ID.png").read_bytes() == b"PNG"

    def test_aas_requires_line_numbers(self, tmp_path: Path, fake_externals: FakeExternals) -> None:
        project = make_project(tmp_path, lineno=False)

        with pytest.raises(ValueError, match="requires line numbers"):
            prepare_submission(
                str(project),
                SubmitOptions(output_dir=str(tmp_path / "o"), target="aas", verify=False),
            )

    def test_aas_keeps_line_numbers(self, tmp_path: Path, fake_externals: FakeExternals) -> None:
        project = make_project(tmp_path, lineno=True)
        out = tmp_path / "o"

        prepare_submission(
            str(project), SubmitOptions(output_dir=str(out), target="aas", verify=False)
        )

        flat = (out / "main.tex").read_text(encoding="utf-8")
        assert "[linenumbers]" in flat

    def test_missing_bbl_is_an_error(self, tmp_path: Path, fake_externals: FakeExternals) -> None:
        project = make_project(tmp_path)
        (project / "main.bbl").unlink()

        with pytest.raises(ValueError, match="\\.bbl"):
            prepare_submission(
                str(project), SubmitOptions(output_dir=str(tmp_path / "o"), verify=False)
            )

    def test_no_bibliography_needs_no_bbl(
        self, tmp_path: Path, fake_externals: FakeExternals
    ) -> None:
        project = make_project(tmp_path, lineno=False)
        (project / "main.bbl").unlink()
        (project / "refs.bib").unlink()
        (project / "main.tex").write_text(
            (project / "main.tex")
            .read_text(encoding="utf-8")
            .replace(
                "\\bibliography{refs}\n",
                "\\begin{thebibliography}{1}\n"
                "\\bibitem{x} Someone. Something.\\end{thebibliography}\n",
            ),
            encoding="utf-8",
        )

        prepare_submission(
            str(project), SubmitOptions(output_dir=str(tmp_path / "o"), verify=False)
        )

        assert (tmp_path / "o" / "main.tex").is_file()

    def test_default_output_is_timestamped_submit_dir(
        self, tmp_path: Path, fake_externals: FakeExternals
    ) -> None:
        project = make_project(tmp_path, lineno=False)

        prepare_submission(str(project), SubmitOptions(verify=False))

        runs = list((project / "submit").iterdir())
        assert len(runs) == 1
        assert (runs[0] / "main.tex").is_file()
        assert (runs[0] / ".gitignore").read_text(encoding="utf-8") == "*\n"

    def test_rerun_ignores_previous_submit_outputs(
        self, tmp_path: Path, fake_externals: FakeExternals
    ) -> None:
        project = make_project(tmp_path, lineno=False)
        prepare_submission(str(project), SubmitOptions(verify=False))
        old_run = next((project / "submit").iterdir())
        old_run.rename(project / "submit" / "20200101-000000")  # distinct timestamp

        prepare_submission(
            str(project), SubmitOptions(verify=False)
        )  # must not see the old main.tex

        assert len(list((project / "submit").iterdir())) == 2
        assert (project / "submit" / "20200101-000000" / "main.tex").is_file()

    def test_output_equal_to_project_is_refused(
        self, tmp_path: Path, fake_externals: FakeExternals
    ) -> None:
        project = make_project(tmp_path)

        with pytest.raises(ValueError, match="must not be the project"):
            prepare_submission(str(project), SubmitOptions(output_dir=str(project), verify=False))

    def test_multiple_roots_need_main(self, tmp_path: Path, fake_externals: FakeExternals) -> None:
        project = make_project(tmp_path)
        (project / "other_root.tex").write_text("\\documentclass{article}\n", encoding="utf-8")

        with pytest.raises(ValueError, match="multiple root"):
            prepare_submission(
                str(project), SubmitOptions(output_dir=str(tmp_path / "o"), verify=False)
            )

    def test_verify_pass_cleans_artifacts(
        self,
        tmp_path: Path,
        fake_externals: FakeExternals,
        monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture,
    ) -> None:
        project = make_project(tmp_path, lineno=False)
        out = tmp_path / "o"
        monkeypatch.setattr(
            "tex_tool.submit.prepare.compile_and_extract", lambda *_args, **_kw: "same words"
        )
        monkeypatch.setattr("tex_tool.submit.prepare.pdf_text", lambda _pdf: "same words")

        prepare_submission(str(project), SubmitOptions(output_dir=str(out)))

        assert not (out / "main.pdf").exists()
        assert not (out / "main.aux").exists()
        captured = capsys.readouterr().out
        assert "Verify (compile method): PASS" in captured
        assert "Verify (processing): PASS" in captured

    def test_verify_refuses_project_without_pdf(
        self,
        tmp_path: Path,
        fake_externals: FakeExternals,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        project = make_project(tmp_path, lineno=False)
        (project / "main.pdf").unlink()
        out = tmp_path / "o"
        compiled = []
        monkeypatch.setattr(
            "tex_tool.submit.prepare.compile_and_extract",
            lambda *_args, **_kw: compiled.append(1) or "same words",
        )

        with pytest.raises(ValueError, match="no main\\.pdf"):
            prepare_submission(str(project), SubmitOptions(output_dir=str(out)))

        assert not compiled  # the refusal comes before any compile

    def test_no_verify_runs_without_pdf(
        self, tmp_path: Path, fake_externals: FakeExternals
    ) -> None:
        project = make_project(tmp_path, lineno=False)
        (project / "main.pdf").unlink()

        prepare_submission(
            str(project), SubmitOptions(output_dir=str(tmp_path / "o"), verify=False)
        )

        assert (tmp_path / "o" / "main.tex").is_file()

    def test_compile_method_file_overrides_vscode(
        self,
        tmp_path: Path,
        fake_externals: FakeExternals,
        monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture,
    ) -> None:
        project = make_project(tmp_path, lineno=False)
        (project / ".vscode").mkdir()
        (project / ".vscode" / "settings.json").write_text(
            '{"latex-workshop.latex.tools": ['
            '{"name": "mk", "command": "latexmk", "args": ["-pdf", "%DOC%"]}], '
            '"latex-workshop.latex.recipes": [{"name": "r", "tools": ["mk"]}]}',
            encoding="utf-8",
        )
        method = tmp_path / "mine.txt"
        method.write_text("xelatex %DOC%.tex\n", encoding="utf-8")
        seen_steps = []
        monkeypatch.setattr(
            "tex_tool.submit.prepare.compile_and_extract",
            lambda _dir, _stem, steps: seen_steps.append(steps) or "same words",
        )
        monkeypatch.setattr("tex_tool.submit.prepare.pdf_text", lambda _pdf: "same words")

        prepare_submission(
            str(project), SubmitOptions(output_dir=str(tmp_path / "o"), compile_method=str(method))
        )

        assert len(seen_steps) == 2  # staged copy + flattened output
        assert seen_steps[0][0].command == "xelatex"
        assert "(--compile-method mine.txt)" in capsys.readouterr().out

    def test_compile_method_file_missing_fails(
        self, tmp_path: Path, fake_externals: FakeExternals
    ) -> None:
        project = make_project(tmp_path, lineno=False)

        with pytest.raises(ValueError, match="compile-method file not found"):
            prepare_submission(
                str(project),
                SubmitOptions(output_dir=str(tmp_path / "o"), compile_method="absent.txt"),
            )

    def test_verify_method_fail_raises(
        self,
        tmp_path: Path,
        fake_externals: FakeExternals,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        project = make_project(tmp_path, lineno=False)
        out = tmp_path / "o"
        monkeypatch.setattr("tex_tool.submit.prepare.pdf_text", lambda _pdf: "stale words")
        monkeypatch.setattr(
            "tex_tool.submit.prepare.compile_and_extract", lambda *_args, **_kw: "fresh words"
        )

        with pytest.raises(RuntimeError, match=r"Verify \(compile method\): FAIL"):
            prepare_submission(str(project), SubmitOptions(output_dir=str(out)))

    def test_verify_processing_fail_raises(
        self,
        tmp_path: Path,
        fake_externals: FakeExternals,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        project = make_project(tmp_path, lineno=False)
        out = tmp_path / "o"
        monkeypatch.setattr("tex_tool.submit.prepare.pdf_text", lambda _pdf: "same words")

        def fake_extract(dir_path, _stem, _steps, *, out=out):
            return "flat words" if Path(dir_path) == out else "same words"

        monkeypatch.setattr("tex_tool.submit.prepare.compile_and_extract", fake_extract)

        with pytest.raises(RuntimeError, match=r"Verify \(processing\): FAIL"):
            prepare_submission(str(project), SubmitOptions(output_dir=str(out)))


class TestFindMainTex:
    def test_single_root(self, tmp_path: Path) -> None:
        project = make_project(tmp_path)
        assert find_main_tex(project) == "main.tex"

    def test_referenced_root_is_not_a_root(self, tmp_path: Path) -> None:
        project = make_project(tmp_path)
        (project / "part.tex").write_text(
            "\\input{main}\n\\documentclass{article}\n", encoding="utf-8"
        )
        # main.tex is referenced from part.tex now: part.tex is the only root.
        assert find_main_tex(project) == "part.tex"


class TestSubmitCli:
    def test_cli_end_to_end_with_fakes(
        self, tmp_path: Path, fake_externals: FakeExternals, capsys: pytest.CaptureFixture
    ) -> None:
        project = make_project(tmp_path, lineno=False)
        out = tmp_path / "paper_submit"

        main(["submit", str(project), "-o", str(out), "--no-verify", "--strip-unused-macros"])

        flat = (out / "main.tex").read_text(encoding="utf-8")
        assert "\\newcommand{\\unused}{X}" not in flat
        assert "Submission-ready copy" in capsys.readouterr().out

    def test_cli_accepts_compile_method_flag(
        self, tmp_path: Path, fake_externals: FakeExternals, capsys: pytest.CaptureFixture
    ) -> None:
        project = make_project(tmp_path, lineno=False)
        out = tmp_path / "o"

        main(["submit", str(project), "-o", str(out), "--no-verify", "--compile-method", "m.txt"])

        assert (out / "main.tex").is_file()

    def test_cli_help_renders_percent_placeholders(self, capsys: pytest.CaptureFixture) -> None:
        # argparse runs help strings through %-formatting: a bare %DOC% crashes it.
        with pytest.raises(SystemExit) as exc:
            main(["submit", "--help"])

        assert exc.value.code == 0
        assert "%DOC%" in capsys.readouterr().out


def _live_tools_present() -> bool:
    return all(
        shutil.which(tool) for tool in ("arxiv_latex_cleaner", "latexpand", "pdflatex", "pdftotext")
    )


@pytest.mark.skipif(
    not _live_tools_present(), reason="TeX toolchain not installed; live test skipped"
)
class TestSubmitLive:
    def test_full_pipeline_on_article_project(self, tmp_path: Path) -> None:
        article = tmp_path / "figsrc" / "fig.tex"
        article.parent.mkdir()
        article.write_text("\\documentclass{article}\\begin{document}x\\end{document}\n")
        real_subprocess.run(
            ["pdflatex", "-interaction=nonstopmode", "-halt-on-error", "fig.tex"],
            cwd=article.parent,
            check=True,
            capture_output=True,
        )

        project = tmp_path / "live"
        (project / "sec").mkdir(parents=True)
        (project / "figs").mkdir()
        (project / "main.tex").write_text(
            "\\documentclass{article}\n"
            "\\usepackage{graphicx}\n"
            "\\newcommand{\\deadmacro}{z}\n"
            "\\begin{document}\n"
            "\\input{sec/intro}\n"
            "\\includegraphics{figs/fig.pdf}\n"
            "\\bibliography{refs}\n"
            "\\end{document}\n",
            encoding="utf-8",
        )
        (project / "sec" / "intro.tex").write_text("Hello intro.\n", encoding="utf-8")
        shutil.copy2(article.parent / "fig.pdf", project / "figs" / "fig.pdf")
        (project / "refs.bib").write_text(
            "@article{doe2020,\n author = {Doe, J.},\n title = {Probe},\n year = {2020},\n}\n",
            encoding="utf-8",
        )
        (project / "main.bbl").write_text(
            "\\begin{thebibliography}{1}\n\\bibitem{doe2020} J.~Doe. Probe. 2020.\n"
            "\\end{thebibliography}\n",
            encoding="utf-8",
        )
        for _ in range(2):  # the user's own build: produces the reference PDF
            real_subprocess.run(
                ["pdflatex", "-interaction=nonstopmode", "-halt-on-error", "main.tex"],
                cwd=project,
                check=True,
                capture_output=True,
            )

        out = tmp_path / "live_submit"
        prepare_submission(
            str(project), SubmitOptions(output_dir=str(out), strip_unused_macros=True)
        )

        flat = (out / "main.tex").read_text(encoding="utf-8")
        assert "lineno" not in flat
        assert "\\deadmacro" not in flat
        assert "Hello intro." in flat
        assert not list(out.rglob("*.bib"))


class TestSubmitLiveAastex701:
    """End-to-end on the AASTeX v7 sample with the tracked aastex701 class."""

    @pytest.mark.skipif(
        not _live_tools_present(), reason="TeX toolchain not installed; live test skipped"
    )
    def test_full_pipeline_on_sample7(self, tmp_path: Path, capsys: pytest.CaptureFixture) -> None:
        project = tmp_path / "v7paper"
        project.mkdir()
        fixture = Path(__file__).parent / "example"
        # byte-safe round trip: sample7 uses the aastex7 (v7.0) class name
        text = (
            (fixture / "sample7.tex")
            .read_text(encoding="latin-1")
            .replace("{aastex7}", "{aastex701}")
        )
        (project / "sample7.tex").write_text(text, encoding="latin-1")
        # the class file ships inside the project, like real AASTeX papers do;
        # TeX searches the working directory first, so this exact file is used
        shutil.copy2(fixture / "aastex701.cls", project / "aastex701.cls")
        real_subprocess.run(  # the user's own build: produces the reference PDF
            ["pdflatex", "-interaction=nonstopmode", "-halt-on-error", "sample7.tex"],
            cwd=project,
            check=True,
            capture_output=True,
        )

        prepare_submission(str(project))  # default output: <project>/submit/<timestamp>

        captured = capsys.readouterr().out
        assert "Verify (compile method): PASS" in captured
        assert "Verify (processing): PASS" in captured
        out = next((project / "submit").iterdir())
        assert (out / "sample7.tex").is_file()
        assert (out / ".gitignore").is_file()
        assert not [p for p in out.rglob("*") if p.suffix in (".aux", ".log", ".pdf")]

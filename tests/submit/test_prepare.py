"""Tests for the submit pipeline with the external CLIs faked."""

import json
from pathlib import Path
import shutil
import subprocess as real_subprocess

import pytest

from tex_tool.cli import main
from tex_tool.submit.config import CONFIG_FILENAME, init_config
from tex_tool.submit.figs import IMAGE_SUFFIXES
from tex_tool.submit.prepare import SubmitOptions, find_main_tex, prepare_submission
from tex_tool.submit.verify import BUILD_ARTIFACT_SUFFIXES, DEFAULT_STEPS

MAIN_TEX = r"""\documentclass[linenumbers]{aastex701}
% TODO secret note
\newcommand{\unused}{X}
\newcommand{\keepme}{K}
\usepackage{graphicx}
\begin{document}
\input{sec/intro}
\keepme
\includegraphics{figs/fig1.pdf}
\bibliography{refs}
\end{document}
"""
INLINE_BIBLIOGRAPHY = r"""\begin{thebibliography}{1}
\bibitem{x} Someone. Something.
\end{thebibliography}
"""
# How a document carries its bibliography: the text replacing MAIN_TEX's
# \bibliography line, and whether the document then needs a <stem>.bbl.
BIBLIOGRAPHIES = {
    "external": ("\\bibliography{refs}\n", True),
    "inline": (INLINE_BIBLIOGRAPHY.rstrip("\n") + "\n", False),
    "none": ("", False),
}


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
        "\\begin{thebibliography}{1}\n\\bibitem{doe2020} Doe.\n\\end{thebibliography}\n",
        encoding="utf-8",
    )
    (project / "main.pdf").write_bytes(b"stale build artifact")
    (project / "draft_notes.tex").write_text("% scratch, never referenced\n", encoding="utf-8")
    # the class the document names, a root file the cleaner keeps, and a root
    # image no figure command references
    (project / "aastex701.cls").write_text("% fake class\n", encoding="utf-8")
    (project / "Makefile").write_text("all:\n\tpdflatex main.tex\n", encoding="utf-8")
    (project / "orcid-ID.png").write_bytes(b"PNG")
    return project


def files(tree: Path) -> list[str]:
    """Relative paths of every file under *tree*, sorted."""
    return sorted(path.relative_to(tree).as_posix() for path in tree.rglob("*") if path.is_file())


def write_config(project: Path, **table: object) -> Path:
    """The project's ``tex_tool.toml`` with a ``[submit]`` table holding *table*."""
    lines = [f"{key} = {json.dumps(value)}" for key, value in table.items()]
    path = project / CONFIG_FILENAME
    path.write_text("[submit]\n" + "\n".join(lines) + "\n", encoding="utf-8")
    return path


class FakeExternals:
    """Fakes arxiv_latex_cleaner (comment strip) and latexpand.

    The cleaner stand-in copies subdirectory trees wholesale and the root
    files except build artifacts, ``.bib`` and images — deliberately not
    what the document needs, so the retention step has both to cut files
    and to copy missing kept files back in from the staging copy.
    """

    def run(self, cmd: list[str], **kwargs: str) -> real_subprocess.CompletedProcess:
        if cmd[0] == "arxiv_latex_cleaner":
            stage = Path(cmd[1])
            out = Path(f"{stage}_arXiv")
            out.mkdir()
            for child in sorted(stage.iterdir()):
                if child.is_dir():
                    shutil.copytree(child, out / child.name)
                elif (
                    child.suffix not in set(BUILD_ARTIFACT_SUFFIXES) | {".bib"}
                    and child.suffix.lower() not in IMAGE_SUFFIXES
                ):
                    shutil.copy2(child, out / child.name)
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


def run_submit(project: Path, out: Path, **options: object) -> None:
    prepare_submission(str(project), SubmitOptions(output_dir=str(out), **options))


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

        run_submit(project, out, verify=False)

        assert files(out) == ["aastex701.cls", "figs/fig1.pdf", "main.bbl", "main.tex"]
        flat = (out / "main.tex").read_text(encoding="utf-8")
        assert "TODO" not in flat
        assert "Intro content." in flat
        assert "\\input{" not in flat
        assert "linenumbers" not in flat
        assert "\\bibliography{refs}" in flat
        assert (out / "figs" / "fig1.pdf").read_bytes() == b"%PDF-fake-original"
        captured = capsys.readouterr().out
        assert "Files kept: 4 — 1 figure(s), class aastex701.cls, bbl main.bbl" in captured
        assert "Not shipped, project root: Makefile, orcid-ID.png, refs.bib" in captured
        assert (
            "Not shipped, other .tex files (inlined when referenced): draft_notes.tex" in captured
        )
        assert "Unused macro definitions: unused" in captured
        assert "Line numbers: none." in captured

        after = {
            p.relative_to(project).as_posix(): (p.read_bytes() if p.is_file() else None)
            for p in project.rglob("*")
        }
        assert after == before

    def test_flatten_figures(self, tmp_path: Path, fake_externals: FakeExternals) -> None:
        project = make_project(tmp_path, lineno=False)
        out = tmp_path / "o"

        run_submit(project, out, flatten_figures=True, verify=False)

        assert files(out) == ["aastex701.cls", "fig1.pdf", "main.bbl", "main.tex"]
        assert (out / "fig1.pdf").read_bytes() == b"%PDF-fake-original"
        assert not (out / "figs").exists()
        flat = (out / "main.tex").read_text(encoding="utf-8")
        assert "\\includegraphics{fig1.pdf}" in flat

    def test_arxiv_refuses_active_line_numbers(
        self, tmp_path: Path, fake_externals: FakeExternals
    ) -> None:
        project = make_project(tmp_path, lineno=True)

        with pytest.raises(ValueError, match="must not carry line numbers"):
            run_submit(project, tmp_path / "o", verify=False)

    def test_strip_unused_macros(self, tmp_path: Path, fake_externals: FakeExternals) -> None:
        project = make_project(tmp_path, lineno=False)
        out = tmp_path / "paper_submit"

        run_submit(project, out, strip_unused_macros=True, verify=False)

        flat = (out / "main.tex").read_text(encoding="utf-8")
        assert "\\newcommand{\\unused}{X}" not in flat
        assert "\\newcommand{\\keepme}{K}" in flat

    def test_aas_requires_line_numbers(self, tmp_path: Path, fake_externals: FakeExternals) -> None:
        project = make_project(tmp_path, lineno=False)

        with pytest.raises(ValueError, match="requires line numbers"):
            run_submit(project, tmp_path / "o", target="aas", verify=False)

    def test_aas_keeps_line_numbers(self, tmp_path: Path, fake_externals: FakeExternals) -> None:
        project = make_project(tmp_path, lineno=True)
        out = tmp_path / "o"

        run_submit(project, out, target="aas", verify=False)

        flat = (out / "main.tex").read_text(encoding="utf-8")
        assert "[linenumbers]" in flat

    def test_missing_bbl_is_an_error(self, tmp_path: Path, fake_externals: FakeExternals) -> None:
        project = make_project(tmp_path)
        (project / "main.bbl").unlink()

        with pytest.raises(ValueError, match="\\.bbl"):
            run_submit(project, tmp_path / "o", verify=False)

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

        prepare_submission(str(project), SubmitOptions(verify=False))  # must not see the old run

        assert len(list((project / "submit").iterdir())) == 2
        assert (project / "submit" / "20200101-000000" / "main.tex").is_file()

    def test_output_equal_to_project_is_refused(
        self, tmp_path: Path, fake_externals: FakeExternals
    ) -> None:
        project = make_project(tmp_path)

        with pytest.raises(ValueError, match="must not be the project"):
            run_submit(project, project, verify=False)

    def test_multiple_roots_need_main(self, tmp_path: Path, fake_externals: FakeExternals) -> None:
        project = make_project(tmp_path)
        (project / "other_root.tex").write_text("\\documentclass{article}\n", encoding="utf-8")

        with pytest.raises(ValueError, match="multiple root"):
            run_submit(project, tmp_path / "o", verify=False)

    def test_main_flag_names_the_root_among_candidates(
        self, tmp_path: Path, fake_externals: FakeExternals
    ) -> None:
        project = make_project(tmp_path, lineno=False)
        (project / "other_root.tex").write_text("\\documentclass{article}\n", encoding="utf-8")

        run_submit(project, tmp_path / "o", main_tex="main.tex", verify=False)

        assert "Intro content." in (tmp_path / "o" / "main.tex").read_text(encoding="utf-8")


class TestRetention:
    """What ships: auto-discovered content plus the hold list, minus the ignore list."""

    def test_unreferenced_images_do_not_ship(
        self, tmp_path: Path, fake_externals: FakeExternals, capsys: pytest.CaptureFixture
    ) -> None:
        project = make_project(tmp_path, lineno=False)
        (project / "old_submit").mkdir()
        (project / "old_submit" / "fig1.pdf").write_bytes(b"%PDF-copy")  # stale tree copy
        (project / "old_submit" / "extra.pdf").write_bytes(b"%PDF-extra")
        (project / "figs" / "unrelated.pdf").write_bytes(b"%PDF-unrel")
        out = tmp_path / "o"

        run_submit(project, out, flatten_figures=True, verify=False)

        # only figs/fig1.pdf is referenced (explicit path in main.tex); the
        # stale same-named copy never reaches the root, so nothing collides
        assert files(out) == ["aastex701.cls", "fig1.pdf", "main.bbl", "main.tex"]
        assert (out / "fig1.pdf").read_bytes() == b"%PDF-fake-original"
        captured = capsys.readouterr().out
        assert "Not shipped, project root: Makefile, orcid-ID.png, refs.bib" in captured
        assert "Not shipped, subdirectories: figs/ (1), old_submit/ (2)" in captured

    def test_bare_graphicspath_reference_keeps_subdir_image(
        self, tmp_path: Path, fake_externals: FakeExternals
    ) -> None:
        # the real-paper shape: images in figures/, referenced by bare name
        project = make_project(tmp_path, lineno=False)
        (project / "main.tex").write_text(
            MAIN_TEX.replace("[linenumbers]", "", 1).replace(
                "\\includegraphics{figs/fig1.pdf}",
                "\\graphicspath{{figs/}}\n\\includegraphics{fig1}",
            ),
            encoding="utf-8",
        )
        out = tmp_path / "o"

        run_submit(project, out, flatten_figures=True, verify=False)

        assert (out / "fig1.pdf").read_bytes() == b"%PDF-fake-original"

    def test_referenced_root_figure_ships(
        self, tmp_path: Path, fake_externals: FakeExternals
    ) -> None:
        project = make_project(tmp_path, lineno=False)
        (project / "logo.pdf").write_bytes(b"%PDF-logo")
        (project / "main.tex").write_text(
            MAIN_TEX.replace("[linenumbers]", "", 1).replace(
                "\\keepme\n", "\\keepme\n\\includegraphics{logo.pdf}\n"
            ),
            encoding="utf-8",
        )
        out = tmp_path / "o"

        run_submit(project, out, verify=False)

        assert (out / "logo.pdf").read_bytes() == b"%PDF-logo"

    def test_root_image_ships_when_held(
        self, tmp_path: Path, fake_externals: FakeExternals
    ) -> None:
        # classes load root files conditionally (AASTeX's orcid-ID.png): the
        # document never names the file, so only the hold list keeps it
        project = make_project(tmp_path, lineno=False)
        write_config(project, hold=["orcid-ID.png"])
        out = tmp_path / "o"

        run_submit(project, out, verify=False)

        assert (out / "orcid-ID.png").read_bytes() == b"PNG"

    def test_the_aastex_template_hold_list_ships_the_orcid_icon(
        self, tmp_path: Path, fake_externals: FakeExternals
    ) -> None:
        # tex-tool submit init writes the template; the next submit run uses it
        project = make_project(tmp_path, lineno=False)
        init_config(project, "aastex")
        out = tmp_path / "o"

        run_submit(project, out, verify=False)

        assert (out / "orcid-ID.png").read_bytes() == b"PNG"

    def test_local_packages_and_class_chain_ship(
        self, tmp_path: Path, fake_externals: FakeExternals, capsys: pytest.CaptureFixture
    ) -> None:
        # what the compile reads beyond figures: the document's packages,
        # the base class its class loads, and the file that class inputs
        project = make_project(tmp_path, lineno=False)
        (project / "main.tex").write_text(
            MAIN_TEX.replace("[linenumbers]", "", 1).replace(
                "\\usepackage{graphicx}", "\\usepackage{graphicx, mymac}"
            ),
            encoding="utf-8",
        )
        (project / "aastex701.cls").write_text(
            "\\LoadClassWithOptions{basecls}\n\\RequirePackage{natbib}\n", encoding="utf-8"
        )
        (project / "basecls.cls").write_text("\\input{base-settings.cfg}\n", encoding="utf-8")
        (project / "base-settings.cfg").write_text("% shared settings\n", encoding="utf-8")
        (project / "mymac.sty").write_text("\\RequirePackage{leaf}\n", encoding="utf-8")
        (project / "leaf.sty").write_text("\\ProvidesPackage{leaf}\n", encoding="utf-8")
        (project / "oldstyle.sty").write_text("% no longer named\n", encoding="utf-8")
        out = tmp_path / "o"

        run_submit(project, out, verify=False)

        assert files(out) == [
            "aastex701.cls",
            "base-settings.cfg",
            "basecls.cls",
            "figs/fig1.pdf",
            "leaf.sty",
            "main.bbl",
            "main.tex",
            "mymac.sty",
        ]
        captured = capsys.readouterr().out
        assert "class aastex701.cls, class basecls.cls, " in captured
        assert "package mymac.sty, package leaf.sty, " in captured
        assert "input base-settings.cfg, bbl main.bbl" in captured
        assert "Not shipped, project root: Makefile, oldstyle.sty, orcid-ID.png" in captured

    def test_hold_list_matches_by_name_glob_and_regex(
        self, tmp_path: Path, fake_externals: FakeExternals, capsys: pytest.CaptureFixture
    ) -> None:
        project = make_project(tmp_path, lineno=False)
        for rel in ("stale/a.txt", "stale/b.log", "old/x.pdf"):
            (project / rel).parent.mkdir(parents=True, exist_ok=True)
            (project / rel).write_bytes(b"x")
        write_config(project, hold=["Makefile", "stale/*.txt", "re:^old/"])
        out = tmp_path / "o"

        run_submit(project, out, verify=False)

        assert files(out) == [
            "Makefile",
            "aastex701.cls",
            "figs/fig1.pdf",
            "main.bbl",
            "main.tex",
            "old/x.pdf",
            "stale/a.txt",
        ]
        assert "held Makefile, old/x.pdf, stale/a.txt" in capsys.readouterr().out

    def test_ignore_list_removes_files(
        self, tmp_path: Path, fake_externals: FakeExternals, capsys: pytest.CaptureFixture
    ) -> None:
        project = make_project(tmp_path, lineno=False)
        write_config(project, ignore=["aastex701.cls", "re:^figs/"])
        out = tmp_path / "o"

        run_submit(project, out, verify=False)

        assert files(out) == ["main.bbl", "main.tex"]
        assert "Ignored — aastex701.cls (aastex701.cls), figs/fig1.pdf (re:^figs/)" in (
            capsys.readouterr().out
        )

    def test_ignore_ranks_above_hold(self, tmp_path: Path, fake_externals: FakeExternals) -> None:
        project = make_project(tmp_path, lineno=False)
        write_config(project, hold=["Makefile"], ignore=["Makefile"])
        out = tmp_path / "o"

        run_submit(project, out, verify=False)

        assert "Makefile" not in files(out)

    def test_ignore_cannot_remove_the_main_file(
        self, tmp_path: Path, fake_externals: FakeExternals
    ) -> None:
        project = make_project(tmp_path, lineno=False)
        write_config(project, ignore=["main.tex"])

        with pytest.raises(ValueError, match=r"removes main\.tex, which the submission needs"):
            run_submit(project, tmp_path / "o", verify=False)

        assert not (tmp_path / "o").exists()  # nothing is written

    def test_ignore_cannot_remove_a_required_bbl(
        self, tmp_path: Path, fake_externals: FakeExternals
    ) -> None:
        project = make_project(tmp_path, lineno=False)
        write_config(project, ignore=["*.bbl"])

        with pytest.raises(ValueError, match=r"removes main\.bbl, which the submission needs"):
            run_submit(project, tmp_path / "o", verify=False)

        assert not (tmp_path / "o").exists()

    def test_held_subdirectory_image_moves_with_flatten_figures(
        self, tmp_path: Path, fake_externals: FakeExternals
    ) -> None:
        project = make_project(tmp_path, lineno=False)
        (project / "branding").mkdir()
        (project / "branding" / "logo.png").write_bytes(b"PNG")
        write_config(project, hold=["branding/logo.png"])
        out = tmp_path / "o"

        run_submit(project, out, flatten_figures=True, verify=False)

        assert (out / "logo.png").read_bytes() == b"PNG"
        assert not (out / "branding").exists()

    def test_stale_bbl_of_an_inline_bibliography_document_can_be_ignored(
        self, tmp_path: Path, fake_externals: FakeExternals
    ) -> None:
        project = make_project(tmp_path, lineno=False)
        (project / "main.tex").write_text(
            MAIN_TEX.replace("[linenumbers]", "", 1).replace(
                "\\bibliography{refs}", INLINE_BIBLIOGRAPHY.rstrip("\n")
            ),
            encoding="utf-8",
        )
        out = tmp_path / "o"

        run_submit(project, out, verify=False)  # a present .bbl always ships
        assert "main.bbl" in files(out)

        write_config(project, ignore=["*.bbl"])
        run_submit(project, out, verify=False)
        assert "main.bbl" not in files(out)

    def test_explicit_hold_list_replaces_the_configured_one(
        self, tmp_path: Path, fake_externals: FakeExternals
    ) -> None:
        project = make_project(tmp_path, lineno=False)
        write_config(project, hold=["Makefile"])
        out = tmp_path / "o"

        run_submit(project, out, hold=["orcid-ID.png"], verify=False)

        assert "orcid-ID.png" in files(out)
        assert "Makefile" not in files(out)

    def test_configuration_file_and_git_metadata_never_ship(
        self, tmp_path: Path, fake_externals: FakeExternals
    ) -> None:
        project = make_project(tmp_path, lineno=False)
        (project / ".git").mkdir()
        (project / ".git" / "config").write_text("[core]\n", encoding="utf-8")
        write_config(project, hold=["*"])  # hold everything
        out = tmp_path / "o"

        run_submit(project, out, verify=False)

        shipped = files(out)
        assert not [rel for rel in shipped if rel.startswith(".git/")]
        assert CONFIG_FILENAME not in shipped
        assert "refs.bib" in shipped
        assert "orcid-ID.png" in shipped
        assert "sec/intro.tex" in shipped  # unconditional: an inlined file ships again

    def test_unmatched_patterns_are_noted(
        self, tmp_path: Path, fake_externals: FakeExternals, capsys: pytest.CaptureFixture
    ) -> None:
        project = make_project(tmp_path, lineno=False)
        write_config(project, hold=["orcid_id.png"], ignore=["absent.cls"])  # a typo: no such file
        out = tmp_path / "o"

        run_submit(project, out, verify=False)

        captured = capsys.readouterr().out
        assert "Note: hold pattern matches no project file: orcid_id.png" in captured
        assert "Note: ignore pattern matches no project file: absent.cls" in captured

    def test_invalid_regex_given_by_hand_is_an_error_naming_the_flag(
        self, tmp_path: Path, fake_externals: FakeExternals
    ) -> None:
        project = make_project(tmp_path, lineno=False)

        with pytest.raises(ValueError, match=r"--ignore, line 1: invalid regular expression"):
            run_submit(project, tmp_path / "o", ignore=["re:("], verify=False)

    def test_invalid_regex_is_an_error(self, tmp_path: Path, fake_externals: FakeExternals) -> None:
        project = make_project(tmp_path, lineno=False)
        write_config(project, ignore=["re:(["])

        with pytest.raises(
            ValueError,
            match=r"tex_tool\.toml \[submit\]\.ignore, line 1: invalid regular expression",
        ):
            run_submit(project, tmp_path / "o", verify=False)

    def test_empty_compile_method_in_the_configuration_is_an_error(
        self, tmp_path: Path, fake_externals: FakeExternals
    ) -> None:
        project = make_project(tmp_path, lineno=False)
        write_config(project, compile_method=[])

        with pytest.raises(
            ValueError, match=r"tex_tool\.toml \[submit\]\.compile_method contains no"
        ):
            run_submit(project, tmp_path / "o")


class TestConfigurationFile:
    """What the project's ``tex_tool.toml`` sets, and what a flag given by hand wins."""

    def test_main_names_the_root_among_candidates(
        self, tmp_path: Path, fake_externals: FakeExternals
    ) -> None:
        project = make_project(tmp_path, lineno=False)
        (project / "other_root.tex").write_text("\\documentclass{article}\n", encoding="utf-8")
        write_config(project, main="main.tex")
        out = tmp_path / "o"

        run_submit(project, out, verify=False)

        assert "Intro content." in (out / "main.tex").read_text(encoding="utf-8")

    def test_main_flag_beats_the_configuration(
        self, tmp_path: Path, fake_externals: FakeExternals
    ) -> None:
        project = make_project(tmp_path, lineno=False)
        (project / "other_root.tex").write_text("\\documentclass{article}\n", encoding="utf-8")
        write_config(project, main="absent.tex")
        out = tmp_path / "o"

        run_submit(project, out, main_tex="main.tex", verify=False)

        assert "Intro content." in (out / "main.tex").read_text(encoding="utf-8")

    def test_output_anchors_at_the_project_root(
        self, tmp_path: Path, fake_externals: FakeExternals
    ) -> None:
        # a relative output in the file is relative to where the file lives
        project = make_project(tmp_path, lineno=False)
        write_config(project, output="deliverable/copy")

        prepare_submission(str(project), SubmitOptions(verify=False))

        assert files(project / "deliverable" / "copy") == [
            ".gitignore",
            "aastex701.cls",
            "figs/fig1.pdf",
            "main.bbl",
            "main.tex",
        ]
        assert not (project / "submit").exists()

    def test_output_flag_beats_the_configuration(
        self, tmp_path: Path, fake_externals: FakeExternals
    ) -> None:
        project = make_project(tmp_path, lineno=False)
        write_config(project, output="deliverable")
        out = tmp_path / "o"

        run_submit(project, out, verify=False)

        assert (out / "main.tex").is_file()
        assert not (project / "deliverable").exists()

    def test_output_equal_to_the_project_is_refused_by_the_configuration(
        self, tmp_path: Path, fake_externals: FakeExternals
    ) -> None:
        project = make_project(tmp_path, lineno=False)
        write_config(project, output=".")

        with pytest.raises(ValueError, match="must not be the project"):
            prepare_submission(str(project), SubmitOptions(verify=False))

    def test_config_flag_replaces_the_discovered_file(
        self, tmp_path: Path, fake_externals: FakeExternals
    ) -> None:
        project = make_project(tmp_path, lineno=False)
        write_config(project, hold=["Makefile"])
        other = tmp_path / "arxiv.toml"
        other.write_text('[submit]\nhold = ["orcid-ID.png"]\n', encoding="utf-8")
        out = tmp_path / "o"

        run_submit(project, out, config=str(other), verify=False)

        assert "orcid-ID.png" in files(out)
        assert "Makefile" not in files(out)

    def test_config_file_given_by_hand_must_exist(
        self, tmp_path: Path, fake_externals: FakeExternals
    ) -> None:
        project = make_project(tmp_path, lineno=False)

        with pytest.raises(ValueError, match="configuration file not found"):
            run_submit(project, tmp_path / "o", config="absent.toml", verify=False)

    def test_config_file_named_by_hand_inside_the_project_never_ships(
        self, tmp_path: Path, fake_externals: FakeExternals
    ) -> None:
        project = make_project(tmp_path, lineno=False)
        other = project / "arxiv.toml"
        other.write_text('[submit]\nhold = ["*"]\n', encoding="utf-8")
        out = tmp_path / "o"

        run_submit(project, out, config=str(other), verify=False)

        assert "arxiv.toml" not in files(out)
        assert "Makefile" in files(out)

    def test_the_projects_own_configuration_file_never_ships_under_another_config(
        self, tmp_path: Path, fake_externals: FakeExternals
    ) -> None:
        # tex_tool.toml is tool state even when --config reads another file:
        # no hold list reaches it
        project = make_project(tmp_path, lineno=False)
        write_config(project, hold=["Makefile"])
        other = project / "arxiv.toml"
        other.write_text('[submit]\nhold = ["*"]\n', encoding="utf-8")
        out = tmp_path / "o"

        run_submit(project, out, config=str(other), verify=False)

        assert CONFIG_FILENAME not in files(out)
        assert "arxiv.toml" not in files(out)
        assert "Makefile" in files(out)

    def test_unknown_key_is_an_error_naming_the_file_and_the_key(
        self, tmp_path: Path, fake_externals: FakeExternals
    ) -> None:
        project = make_project(tmp_path, lineno=False)
        write_config(project, hodl=["Makefile"])

        with pytest.raises(ValueError, match=r"tex_tool\.toml: unknown key submit\.hodl"):
            run_submit(project, tmp_path / "o", verify=False)

    def test_switches_come_from_the_configuration(
        self, tmp_path: Path, fake_externals: FakeExternals
    ) -> None:
        project = make_project(tmp_path, lineno=False)
        write_config(project, flatten_figures=True, strip_unused_macros=True)
        out = tmp_path / "o"

        run_submit(project, out, verify=False)

        flat = (out / "main.tex").read_text(encoding="utf-8")
        assert files(out) == ["aastex701.cls", "fig1.pdf", "main.bbl", "main.tex"]
        assert "\\newcommand{\\unused}{X}" not in flat

    def test_target_comes_from_the_configuration_and_the_flag_beats_it(
        self, tmp_path: Path, fake_externals: FakeExternals
    ) -> None:
        project = make_project(tmp_path, lineno=False)
        write_config(project, target="aas")  # an AAS project states its target once
        out = tmp_path / "o"

        with pytest.raises(ValueError, match="requires line numbers"):
            run_submit(project, out, verify=False)

        run_submit(project, out, target="arxiv", verify=False)

        assert (out / "main.tex").is_file()

    def test_verify_off_in_the_configuration_needs_no_project_pdf(
        self,
        tmp_path: Path,
        fake_externals: FakeExternals,
        monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture,
    ) -> None:
        project = make_project(tmp_path, lineno=False)
        (project / "main.pdf").unlink()
        write_config(project, verify=False)
        compiled = []
        monkeypatch.setattr(
            "tex_tool.submit.prepare.compile_and_extract",
            lambda *_args, **_kw: compiled.append(1) or "same words",
        )
        out = tmp_path / "o"

        run_submit(project, out)

        assert (out / "main.tex").is_file()
        assert not compiled
        assert "Verify" not in capsys.readouterr().out

    def test_keep_pdf_comes_from_the_configuration(
        self,
        tmp_path: Path,
        fake_externals: FakeExternals,
        monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture,
    ) -> None:
        project = make_project(tmp_path, lineno=False)
        write_config(project, keep_pdf=True)
        out = tmp_path / "o"

        def fake_extract(dir_path, _stem, _steps):
            (Path(dir_path) / "main.pdf").write_bytes(b"%PDF-built")
            return "same words"

        monkeypatch.setattr("tex_tool.submit.prepare.compile_and_extract", fake_extract)
        monkeypatch.setattr("tex_tool.submit.prepare.pdf_text", lambda _pdf: "same words")

        run_submit(project, out)

        assert (out / "main.pdf").read_bytes() == b"%PDF-built"
        assert "Kept main.pdf in the output directory (keep_pdf)." in capsys.readouterr().out

    def test_a_flag_beats_the_configuration_in_both_directions(
        self,
        tmp_path: Path,
        fake_externals: FakeExternals,
        monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture,
    ) -> None:
        # the file turns figure flattening on and verification off; the flags
        # say the opposite for this one run
        project = make_project(tmp_path, lineno=False)
        write_config(project, flatten_figures=True, verify=False)
        out = tmp_path / "o"
        monkeypatch.setattr(
            "tex_tool.submit.prepare.compile_and_extract", lambda *_args, **_kw: "same words"
        )
        monkeypatch.setattr("tex_tool.submit.prepare.pdf_text", lambda _pdf: "same words")

        run_submit(project, out, flatten_figures=False, verify=True)

        assert files(out) == ["aastex701.cls", "figs/fig1.pdf", "main.bbl", "main.tex"]
        assert "Verify (processing): PASS" in capsys.readouterr().out


class TestVerify:
    @pytest.mark.parametrize("bibliography", sorted(BIBLIOGRAPHIES))
    def test_bibliography_states_pass_verification(
        self,
        tmp_path: Path,
        fake_externals: FakeExternals,
        monkeypatch: pytest.MonkeyPatch,
        bibliography: str,
    ) -> None:
        # a document with an external .bib + .bbl, one with an inline
        # thebibliography, and one without any bibliography all go through
        # verification; each ships exactly the bibliography it has
        source, needs_bbl = BIBLIOGRAPHIES[bibliography]
        project = make_project(tmp_path, lineno=False)
        (project / "main.tex").write_text(
            MAIN_TEX.replace("[linenumbers]", "", 1).replace("\\bibliography{refs}\n", source),
            encoding="utf-8",
        )
        if not needs_bbl:
            (project / "main.bbl").unlink()
            (project / "refs.bib").unlink()
        out = tmp_path / "o"
        monkeypatch.setattr(
            "tex_tool.submit.prepare.compile_and_extract", lambda *_args, **_kw: "same words"
        )
        monkeypatch.setattr("tex_tool.submit.prepare.pdf_text", lambda _pdf: "same words")

        run_submit(project, out)

        flat = (out / "main.tex").read_text(encoding="utf-8")
        if bibliography == "none":
            assert "bibliography" not in flat
        else:
            assert source.rstrip("\n") in flat
        assert files(out) == sorted(
            ["aastex701.cls", "figs/fig1.pdf", "main.tex"] + (["main.bbl"] if needs_bbl else [])
        )

    def test_pass_cleans_artifacts(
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

        run_submit(project, out)

        assert not (out / "main.pdf").exists()
        assert not (out / "main.aux").exists()
        captured = capsys.readouterr().out
        assert "Verify (compile method): PASS" in captured
        assert "Verify (processing): PASS" in captured

    def test_refuses_project_without_pdf(
        self,
        tmp_path: Path,
        fake_externals: FakeExternals,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        project = make_project(tmp_path, lineno=False)
        (project / "main.pdf").unlink()
        compiled = []
        monkeypatch.setattr(
            "tex_tool.submit.prepare.compile_and_extract",
            lambda *_args, **_kw: compiled.append(1) or "same words",
        )

        with pytest.raises(ValueError, match="no main\\.pdf"):
            run_submit(project, tmp_path / "o")

        assert not compiled  # the refusal comes before any compile

    def test_no_verify_runs_without_pdf(
        self, tmp_path: Path, fake_externals: FakeExternals, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        project = make_project(tmp_path, lineno=False)
        (project / "main.pdf").unlink()
        compiled = []
        monkeypatch.setattr(
            "tex_tool.submit.prepare.compile_pdf",
            lambda *_args, **_kw: compiled.append(1),
        )

        run_submit(project, tmp_path / "o", verify=False)

        assert (tmp_path / "o" / "main.tex").is_file()
        assert not compiled  # nothing is compiled without verification

    def test_keep_pdf_keeps_the_output_pdf(
        self,
        tmp_path: Path,
        fake_externals: FakeExternals,
        monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture,
    ) -> None:
        project = make_project(tmp_path, lineno=False)
        out = tmp_path / "o"

        def fake_extract(dir_path, _stem, _steps):
            (Path(dir_path) / "main.pdf").write_bytes(b"%PDF-built")
            (Path(dir_path) / "main.aux").write_text("aux", encoding="utf-8")
            return "same words"

        monkeypatch.setattr("tex_tool.submit.prepare.compile_and_extract", fake_extract)
        monkeypatch.setattr("tex_tool.submit.prepare.pdf_text", lambda _pdf: "same words")

        run_submit(project, out, keep_pdf=True)

        assert (out / "main.pdf").read_bytes() == b"%PDF-built"
        assert not (out / "main.aux").exists()
        assert "Kept main.pdf in the output directory (keep_pdf)." in capsys.readouterr().out

    def test_keep_pdf_without_verification_builds_the_output_once(
        self,
        tmp_path: Path,
        fake_externals: FakeExternals,
        monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture,
    ) -> None:
        project = make_project(tmp_path, lineno=False)
        (project / "main.pdf").unlink()  # no verification: the project's PDF is not needed
        out = tmp_path / "o"
        built = []

        def fake_compile(dir_path, stem, steps):
            built.append((Path(dir_path), stem, steps))
            (Path(dir_path) / f"{stem}.pdf").write_bytes(b"%PDF-built")
            (Path(dir_path) / f"{stem}.log").write_text("log", encoding="utf-8")
            return Path(dir_path) / f"{stem}.pdf"

        monkeypatch.setattr("tex_tool.submit.prepare.compile_pdf", fake_compile)
        compared = []
        monkeypatch.setattr(
            "tex_tool.submit.prepare.compile_and_extract",
            lambda *_args, **_kw: compared.append(1) or "words",
        )
        monkeypatch.setattr(
            "tex_tool.submit.prepare.pdf_text", lambda _pdf: compared.append(1) or "words"
        )

        run_submit(project, out, verify=False, keep_pdf=True)

        assert built == [(out, "main", DEFAULT_STEPS)]
        assert (out / "main.pdf").read_bytes() == b"%PDF-built"
        assert not (out / "main.log").exists()
        assert not compared
        captured = capsys.readouterr().out
        assert "Building main.pdf from the flattened copy (compile method: " in captured
        assert "Kept main.pdf in the output directory (keep_pdf)." in captured

    def test_project_build_pdf_never_ships(
        self, tmp_path: Path, fake_externals: FakeExternals
    ) -> None:
        # the project's own <stem>.pdf is a build artifact of the user's
        # editor: with --no-verify nothing is compiled, and the file itself
        # never reaches the deliverable
        project = make_project(tmp_path, lineno=False)
        (project / "old_submit").mkdir()
        (project / "old_submit" / "main.pdf").write_bytes(b"%PDF-stale-copy")

        run_submit(project, tmp_path / "o", verify=False)

        assert files(tmp_path / "o") == ["aastex701.cls", "figs/fig1.pdf", "main.bbl", "main.tex"]

    def test_build_artifacts_are_dropped_from_the_stage_only(
        self, tmp_path: Path, fake_externals: FakeExternals
    ) -> None:
        # <stem>.* build artifacts are removed from the staging copy before
        # the cleaner runs; the project keeps every byte of them
        project = make_project(tmp_path, lineno=False)
        (project / "main.aux").write_text("aux", encoding="utf-8")
        (project / "main.log").write_text("log", encoding="utf-8")
        artifacts = ("main.aux", "main.log", "main.pdf")
        before = {rel: (project / rel).read_bytes() for rel in artifacts}

        run_submit(project, tmp_path / "o", verify=False)

        assert files(tmp_path / "o") == ["aastex701.cls", "figs/fig1.pdf", "main.bbl", "main.tex"]
        assert {rel: (project / rel).read_bytes() for rel in artifacts} == before

    def test_compile_method_given_by_hand_overrides_vscode(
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
        # the configuration file's method loses against the explicit flag, the .vscode recipe too
        write_config(project, compile_method=["lualatex %DOC%.tex"])
        seen_steps = []
        monkeypatch.setattr(
            "tex_tool.submit.prepare.compile_and_extract",
            lambda _dir, _stem, steps: seen_steps.append(steps) or "same words",
        )
        monkeypatch.setattr("tex_tool.submit.prepare.pdf_text", lambda _pdf: "same words")

        run_submit(project, tmp_path / "o", compile_method=["xelatex %DOC%.tex"])

        assert len(seen_steps) == 2  # staged copy + flattened output
        assert seen_steps[0][0].command == "xelatex"
        assert "(--compile-method)" in capsys.readouterr().out

    def test_compile_method_in_the_configuration_file_is_used(
        self,
        tmp_path: Path,
        fake_externals: FakeExternals,
        monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture,
    ) -> None:
        # compile_method in tex_tool.toml outranks the .vscode recipe; the file never ships
        project = make_project(tmp_path, lineno=False)
        (project / ".vscode").mkdir()
        (project / ".vscode" / "settings.json").write_text(
            '{"latex-workshop.latex.tools": ['
            '{"name": "mk", "command": "latexmk", "args": ["-pdf", "%DOC%"]}], '
            '"latex-workshop.latex.recipes": [{"name": "r", "tools": ["mk"]}]}',
            encoding="utf-8",
        )
        write_config(project, compile_method=["xelatex %DOC%.tex"])
        seen_steps = []
        monkeypatch.setattr(
            "tex_tool.submit.prepare.compile_and_extract",
            lambda _dir, _stem, steps: seen_steps.append(steps) or "same words",
        )
        monkeypatch.setattr("tex_tool.submit.prepare.pdf_text", lambda _pdf: "same words")
        out = tmp_path / "o"

        run_submit(project, out)

        assert len(seen_steps) == 2
        assert seen_steps[0][0].command == "xelatex"
        assert "(tex_tool.toml [submit].compile_method)" in capsys.readouterr().out
        assert files(out) == ["aastex701.cls", "figs/fig1.pdf", "main.bbl", "main.tex"]

    def test_compile_method_given_by_hand_without_commands_fails(
        self, tmp_path: Path, fake_externals: FakeExternals
    ) -> None:
        project = make_project(tmp_path, lineno=False)

        with pytest.raises(ValueError, match=r"--compile-method contains no commands"):
            run_submit(project, tmp_path / "o", compile_method=[])

    def test_method_fail_raises(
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
            run_submit(project, out)

    def test_processing_fail_raises(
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
            run_submit(project, out)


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

        main(
            ["submit", "run", str(project), "-o", str(out), "--no-verify", "--strip-unused-macros"]
        )

        flat = (out / "main.tex").read_text(encoding="utf-8")
        assert "\\newcommand{\\unused}{X}" not in flat
        assert "Submission-ready copy" in capsys.readouterr().out

    def test_cli_accepts_list_flags(self, tmp_path: Path, fake_externals: FakeExternals) -> None:
        project = make_project(tmp_path, lineno=False)
        write_config(project, hold=["orcid-ID.png"])  # the flags replace the file's lists
        out = tmp_path / "o"

        main(
            [
                "submit",
                "run",
                str(project),
                "-o",
                str(out),
                "--no-verify",
                "--hold",
                '["Makefile"]',
                "--ignore",
                '["aastex701.cls"]',
            ]
        )

        assert files(out) == ["Makefile", "figs/fig1.pdf", "main.bbl", "main.tex"]

    def test_cli_list_flags_speak_the_configuration_file_s_syntax(
        self, tmp_path: Path, fake_externals: FakeExternals
    ) -> None:
        # the array is read by the configuration file's own parser: literal
        # strings keep a backslash, comments and blank strings are skipped
        project = make_project(tmp_path, lineno=False)
        out = tmp_path / "o"

        main(
            [
                "submit",
                "run",
                str(project),
                "-o",
                str(out),
                "--no-verify",
                "--hold",
                "['Makefile', '# a comment', '']",
                "--ignore",
                "['re:^figs/']",
            ]
        )

        assert files(out) == ["Makefile", "aastex701.cls", "main.bbl", "main.tex"]

    def test_cli_empty_array_replaces_the_configured_list(
        self, tmp_path: Path, fake_externals: FakeExternals
    ) -> None:
        project = make_project(tmp_path, lineno=False)
        write_config(project, hold=["Makefile"])
        out = tmp_path / "o"

        main(["submit", "run", str(project), "-o", str(out), "--no-verify", "--hold", "[]"])

        assert "Makefile" not in files(out)

    def test_cli_rejects_a_list_flag_that_is_not_an_array(
        self, tmp_path: Path, fake_externals: FakeExternals, capsys: pytest.CaptureFixture
    ) -> None:
        # a bare file path, or an array the shell split apart, is a usage error
        project = make_project(tmp_path, lineno=False)

        with pytest.raises(SystemExit) as exc:
            main(["submit", "run", str(project), "-o", str(tmp_path / "o"), "--hold", "hold.txt"])

        assert exc.value.code == 2
        assert "argument --hold: an array of strings as in tex_tool.toml was expected" in (
            capsys.readouterr().err
        )
        assert not (tmp_path / "o").exists()

    def test_cli_accepts_compile_method_flag(
        self, tmp_path: Path, fake_externals: FakeExternals
    ) -> None:
        project = make_project(tmp_path, lineno=False)
        out = tmp_path / "o"

        main(
            [
                "submit",
                "run",
                str(project),
                "-o",
                str(out),
                "--no-verify",
                "--compile-method",
                '["pdflatex %DOC%.tex"]',
            ]
        )

        assert (out / "main.tex").is_file()

    def test_a_broken_compile_method_is_an_error_even_without_a_compile(
        self, tmp_path: Path, fake_externals: FakeExternals
    ) -> None:
        # the configuration is validated as a whole before anything is written
        project = make_project(tmp_path, lineno=False)

        with pytest.raises(SystemExit, match="unsupported placeholder"):
            main(
                [
                    "submit",
                    "run",
                    str(project),
                    "-o",
                    str(tmp_path / "o"),
                    "--no-verify",
                    "--compile-method",
                    '["pdflatex %BROKEN%.tex"]',
                ]
            )

        assert not (tmp_path / "o").exists()

    def test_cli_switch_flags_beat_the_configuration(
        self,
        tmp_path: Path,
        fake_externals: FakeExternals,
        monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture,
    ) -> None:
        # the file flattens, strips and skips verification; the flags undo
        # all three for this one run
        project = make_project(tmp_path, lineno=False)
        write_config(project, flatten_figures=True, strip_unused_macros=True, verify=False)
        out = tmp_path / "o"
        monkeypatch.setattr(
            "tex_tool.submit.prepare.compile_and_extract", lambda *_args, **_kw: "same words"
        )
        monkeypatch.setattr("tex_tool.submit.prepare.pdf_text", lambda _pdf: "same words")

        main(
            [
                "submit",
                "run",
                str(project),
                "-o",
                str(out),
                "--no-flatten-figures",
                "--no-strip-unused-macros",
                "--verify",
            ]
        )

        flat = (out / "main.tex").read_text(encoding="utf-8")
        assert (out / "figs" / "fig1.pdf").is_file()
        assert "\\newcommand{\\unused}{X}" in flat
        assert "Verify (processing): PASS" in capsys.readouterr().out

    def test_cli_accepts_keep_pdf_flag(
        self, tmp_path: Path, fake_externals: FakeExternals, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        project = make_project(tmp_path, lineno=False)
        write_config(project, keep_pdf=False)  # the flag turns on what the file turns off
        out = tmp_path / "o"
        monkeypatch.setattr(
            "tex_tool.submit.prepare.compile_pdf",
            lambda dir_path, stem, _steps: (Path(dir_path) / f"{stem}.pdf").write_bytes(b"PDF"),
        )

        main(["submit", "run", str(project), "-o", str(out), "--no-verify", "--keep-pdf"])

        assert (out / "main.pdf").read_bytes() == b"PDF"

    def test_cli_help_renders_percent_placeholders(self, capsys: pytest.CaptureFixture) -> None:
        # argparse runs help strings through %-formatting: a bare %DOC% crashes it.
        with pytest.raises(SystemExit) as exc:
            main(["submit", "run", "--help"])

        out = capsys.readouterr().out
        assert exc.value.code == 0
        assert "%DOC%" in out
        assert "--no-flatten-figures" in out  # every switch has its --no- form
        assert "--verify" in out


def _live_tools_present() -> bool:
    return all(
        shutil.which(tool) for tool in ("arxiv_latex_cleaner", "latexpand", "pdflatex", "pdftotext")
    )


@pytest.mark.skipif(
    not _live_tools_present(), reason="TeX toolchain not installed; live test skipped"
)
class TestSubmitLive:
    """The external-bibliography state (``\\bibliography`` plus a ``.bbl``) on a real toolchain."""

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
        (project / "data").mkdir()
        (project / "main.tex").write_text(
            "\\documentclass{article}\n"
            "\\usepackage{graphicx}\n"
            "\\usepackage{mymac}\n"
            "\\newcommand{\\deadmacro}{z}\n"
            "\\begin{document}\n"
            "\\input{sec/intro}\n"
            "\\pkgword\n"
            "\\includegraphics{figs/fig.pdf}\n"
            "\\bibliography{refs}\n"
            "\\end{document}\n",
            encoding="utf-8",
        )
        (project / "sec" / "intro.tex").write_text("Hello intro.\n", encoding="utf-8")
        # a local package chain the compile reads, and a style nothing names
        (project / "mymac.sty").write_text(
            "\\ProvidesPackage{mymac}\n\\RequirePackage{mysub}\n", encoding="utf-8"
        )
        (project / "mysub.sty").write_text(
            "\\ProvidesPackage{mysub}\n\\newcommand{\\pkgword}{pkgword}\n", encoding="utf-8"
        )
        (project / "oldstyle.sty").write_text("% no longer named\n", encoding="utf-8")
        shutil.copy2(article.parent / "fig.pdf", project / "figs" / "fig.pdf")
        (project / "data" / "keep-me.txt").write_text(
            "held through the config directory\n", encoding="utf-8"
        )
        (project / "README.txt").write_text("no figure command names this file\n", encoding="utf-8")
        (project / "tex_tool.toml").write_text(
            '[submit]\nhold = ["data/keep-me.txt"]\n', encoding="utf-8"
        )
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
            str(project),
            SubmitOptions(output_dir=str(out), strip_unused_macros=True, keep_pdf=True),
        )

        flat = (out / "main.tex").read_text(encoding="utf-8")
        assert "lineno" not in flat
        assert "\\deadmacro" not in flat
        assert "Hello intro." in flat
        # the package chain ships (the compile would fail without it: \pkgword
        # is defined there), the unnamed style stays behind
        assert files(out) == [
            "data/keep-me.txt",
            "figs/fig.pdf",
            "main.bbl",
            "main.pdf",
            "main.tex",
            "mymac.sty",
            "mysub.sty",
        ]
        assert (out / "main.pdf").read_bytes().startswith(b"%PDF")  # built from the deliverable


class TestSubmitLiveAastex701:
    """End-to-end on the AASTeX v7 sample skeleton with the tracked aastex701 class.

    The skeleton carries no bibliography; the cases add an inline
    ``thebibliography`` (the external-bibliography state runs live in
    ``TestSubmitLive`` on the article project).
    """

    INLINE_BIBLIOGRAPHY = (
        "\n\\begin{thebibliography}{}\n\n"
        "\\bibitem[Jing et al.(2024)]{Jing2024} Jing, T., Li, C., et al.\\ 2024, \\apj, 000, 1\n\n"
        "\\end{thebibliography}\n"
    )

    @pytest.mark.skipif(
        not _live_tools_present(), reason="TeX toolchain not installed; live test skipped"
    )
    @pytest.mark.parametrize("bibliography", ["none", "inline"])
    def test_full_pipeline_on_sample7(
        self, tmp_path: Path, capsys: pytest.CaptureFixture, bibliography: str
    ) -> None:
        project = tmp_path / "v7paper"
        project.mkdir()
        fixture = Path(__file__).parent / "example"
        # byte-safe round trip: sample7 uses the aastex7 (v7.0) class name
        text = (
            (fixture / "sample7.tex")
            .read_text(encoding="latin-1")
            .replace("{aastex7}", "{aastex701}")
        )
        if bibliography == "inline":
            text = text.replace("\\end{document}", self.INLINE_BIBLIOGRAPHY + "\\end{document}")
        (project / "sample7.tex").write_text(text, encoding="latin-1")
        # the class file ships inside the project, like real AASTeX papers do;
        # TeX searches the working directory first, so this exact file is used
        shutil.copy2(fixture / "aastex701.cls", project / "aastex701.cls")
        for _ in range(2):  # the user's own build: produces the reference PDF
            real_subprocess.run(
                ["pdflatex", "-interaction=nonstopmode", "-halt-on-error", "sample7.tex"],
                cwd=project,
                check=True,
                capture_output=True,
            )

        prepare_submission(str(project))  # default output: <project>/submit/<timestamp>

        captured = capsys.readouterr().out
        assert "Verify (compile method): PASS" in captured
        assert "Verify (processing): PASS" in captured
        assert "Not shipped: nothing — every project file ships." in captured
        out = next((project / "submit").iterdir())
        assert files(out) == [".gitignore", "aastex701.cls", "sample7.tex"]
        flat = (out / "sample7.tex").read_text(encoding="latin-1")
        assert ("\\begin{thebibliography}" in flat) == (bibliography == "inline")

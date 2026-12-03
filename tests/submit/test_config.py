"""Tests for the per-project configuration directory: the lookup and the templates."""

from pathlib import Path

import pytest

from tex_tool.cli import main
from tex_tool.submit.config import (
    COMPILE_METHOD_FILENAME,
    HOLD_FILENAME,
    IGNORE_FILENAME,
    available_templates,
    init_config,
    resolve_config_file,
    templates_dir,
)


class TestResolveConfigFile:
    def test_explicit_path_wins(self, tmp_path: Path) -> None:
        (tmp_path / ".tex-tool").mkdir()
        (tmp_path / ".tex-tool" / COMPILE_METHOD_FILENAME).write_text("xelatex %DOC%\n")

        resolved = resolve_config_file(tmp_path, "mine.txt", COMPILE_METHOD_FILENAME)

        assert resolved == Path("mine.txt")  # not checked for existence here

    def test_config_directory_file_when_present(self, tmp_path: Path) -> None:
        (tmp_path / ".tex-tool").mkdir()
        expected = tmp_path / ".tex-tool" / COMPILE_METHOD_FILENAME
        expected.write_text("xelatex %DOC%\n")

        assert resolve_config_file(tmp_path, None, COMPILE_METHOD_FILENAME) == expected

    def test_none_without_either(self, tmp_path: Path) -> None:
        assert resolve_config_file(tmp_path, None, COMPILE_METHOD_FILENAME) is None


class TestTemplates:
    def test_the_aastex_template_holds_the_orcid_icon_only(self) -> None:
        assert available_templates() == ["aastex"]
        held = (templates_dir() / "aastex" / HOLD_FILENAME).read_text(encoding="utf-8")
        patterns = [line for line in held.splitlines() if line and not line.startswith("#")]

        assert patterns == ["orcid-ID.png"]

    def test_init_writes_the_missing_files(self, tmp_path: Path) -> None:
        project = tmp_path / "paper"
        project.mkdir()

        written = init_config(project, "aastex")

        assert [(path.relative_to(project).as_posix(), new) for path, new in written] == [
            (".tex-tool/hold.txt", True)
        ]
        assert (project / ".tex-tool" / HOLD_FILENAME).is_file()

    def test_init_leaves_existing_files_unchanged(self, tmp_path: Path) -> None:
        # the project's own lists are the user's work: a template never replaces them
        project = tmp_path / "paper"
        (project / ".tex-tool").mkdir(parents=True)
        (project / ".tex-tool" / HOLD_FILENAME).write_text("Makefile\n", encoding="utf-8")
        (project / ".tex-tool" / IGNORE_FILENAME).write_text("*.bst\n", encoding="utf-8")

        written = init_config(project, "aastex")

        assert [new for _, new in written] == [False]
        assert (project / ".tex-tool" / HOLD_FILENAME).read_text(encoding="utf-8") == "Makefile\n"
        assert (project / ".tex-tool" / IGNORE_FILENAME).read_text(encoding="utf-8") == "*.bst\n"

    def test_init_is_idempotent(self, tmp_path: Path) -> None:
        project = tmp_path / "paper"
        project.mkdir()

        init_config(project, "aastex")
        written = init_config(project, "aastex")

        assert [new for _, new in written] == [False]

    def test_unknown_template_is_an_error_naming_the_available_ones(self, tmp_path: Path) -> None:
        with pytest.raises(ValueError, match="unknown template 'revtex'; available: aastex"):
            init_config(tmp_path, "revtex")


class TestInitCli:
    def test_writes_into_the_project_and_names_the_template_directory(
        self, tmp_path: Path, capsys: pytest.CaptureFixture
    ) -> None:
        project = tmp_path / "paper"
        project.mkdir()

        main(["submit", "init", str(project), "--template", "aastex"])

        assert (project / ".tex-tool" / HOLD_FILENAME).is_file()
        out = capsys.readouterr().out
        assert out.splitlines() == [
            f"Wrote {project.resolve() / '.tex-tool' / HOLD_FILENAME}",
            f"Template directory: {templates_dir()}",
        ]

    def test_existing_file_is_reported_left_unchanged(
        self, tmp_path: Path, capsys: pytest.CaptureFixture
    ) -> None:
        project = tmp_path / "paper"
        (project / ".tex-tool").mkdir(parents=True)
        (project / ".tex-tool" / HOLD_FILENAME).write_text("Makefile\n", encoding="utf-8")

        main(["submit", "init", str(project), "-t", "aastex"])

        assert f"Exists, left unchanged: {project.resolve() / '.tex-tool' / HOLD_FILENAME}" in (
            capsys.readouterr().out
        )
        assert (project / ".tex-tool" / HOLD_FILENAME).read_text(encoding="utf-8") == "Makefile\n"

    def test_list_prints_the_templates_and_writes_nothing(
        self, tmp_path: Path, capsys: pytest.CaptureFixture
    ) -> None:
        main(["submit", "init", str(tmp_path), "--list"])

        assert capsys.readouterr().out.splitlines() == [
            f"Template directory: {templates_dir()}",
            "  aastex: hold.txt",
        ]
        assert list(tmp_path.iterdir()) == []

    def test_template_or_list_is_required(self) -> None:
        with pytest.raises(SystemExit):
            main(["submit", "init"])

    def test_missing_project_directory_is_an_error(self, tmp_path: Path) -> None:
        with pytest.raises(SystemExit, match="project directory not found"):
            main(["submit", "init", str(tmp_path / "absent"), "--template", "aastex"])

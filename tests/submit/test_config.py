"""Tests for the per-project configuration file: parsing, discovery, and the templates."""

from pathlib import Path

import pytest

from tex_tool.cli import main
from tex_tool.submit.config import (
    CONFIG_FILENAME,
    SubmitConfig,
    available_templates,
    discover_config,
    init_config,
    load_config,
    parse_config,
    template_path,
    templates_dir,
)

SOURCE = Path("tex_tool.toml")


class TestDiscoverConfig:
    def test_explicit_path_wins(self, tmp_path: Path) -> None:
        (tmp_path / CONFIG_FILENAME).write_text("[submit]\nmain = 'a.tex'\n", encoding="utf-8")

        resolved = discover_config(tmp_path, "mine.toml")

        assert resolved == Path("mine.toml").resolve()  # not checked for existence here

    def test_project_file_when_present(self, tmp_path: Path) -> None:
        expected = tmp_path / CONFIG_FILENAME
        expected.write_text("", encoding="utf-8")

        assert discover_config(tmp_path, None) == expected

    def test_none_without_either(self, tmp_path: Path) -> None:
        assert discover_config(tmp_path, None) is None


class TestParseConfig:
    def test_every_key(self) -> None:
        text = (
            "[submit]\n"
            'main = "sample7.tex"\n'
            'output = "submit/arxiv"\n'
            'compile_method = ["latexmk -pdf %DOC%"]\n'
            'hold = ["orcid-ID.png", "re:^old/"]\n'
            'ignore = ["*.bst"]\n'
            'target = "aas"\n'
            "flatten_figures = true\n"
            "strip_unused_macros = true\n"
            "verify = false\n"
            "keep_pdf = true\n"
        )

        config = parse_config(text, SOURCE)

        assert config == SubmitConfig(
            main="sample7.tex",
            output="submit/arxiv",
            compile_method=("latexmk -pdf %DOC%",),
            hold=("orcid-ID.png", "re:^old/"),
            ignore=("*.bst",),
            target="aas",
            flatten_figures=True,
            strip_unused_macros=True,
            verify=False,
            keep_pdf=True,
        )

    def test_no_file_content_sets_nothing(self) -> None:
        assert parse_config("", SOURCE) == SubmitConfig()
        assert parse_config("[submit]\n", SOURCE) == SubmitConfig()
        assert parse_config("# a comment only\n", SOURCE) == SubmitConfig()

    def test_invalid_toml_names_the_file(self) -> None:
        with pytest.raises(ValueError, match="invalid TOML"):
            parse_config("[submit\nhold = [\n", SOURCE)

    def test_unknown_key_is_an_error(self) -> None:
        with pytest.raises(ValueError, match=r"unknown key submit\.hodl"):
            parse_config('[submit]\nhodl = ["x"]\n', SOURCE)

    def test_unknown_table_is_an_error(self) -> None:
        with pytest.raises(ValueError, match=r"unknown table \[bib\]"):
            parse_config('[bib]\nmain = "x"\n', SOURCE)

    def test_wrong_types_are_errors(self) -> None:
        with pytest.raises(ValueError, match=r"submit\.main must be a string, not list"):
            parse_config('[submit]\nmain = ["a"]\n', SOURCE)
        with pytest.raises(ValueError, match=r"submit\.hold must be an array of strings, not str"):
            parse_config('[submit]\nhold = "orcid-ID.png"\n', SOURCE)
        with pytest.raises(ValueError, match=r"submit\.ignore must be an array of strings"):
            parse_config("[submit]\nignore = [1]\n", SOURCE)
        with pytest.raises(ValueError, match=r"submit\.flatten_figures must be a boolean, not str"):
            parse_config('[submit]\nflatten_figures = "yes"\n', SOURCE)

    def test_target_outside_the_two_names_is_an_error(self) -> None:
        with pytest.raises(
            ValueError, match=r'submit\.target must be "arxiv" or "aas", not .revtex.'
        ):
            parse_config('[submit]\ntarget = "revtex"\n', SOURCE)


class TestLoadConfig:
    def test_no_file_is_empty_and_a_missing_file_is_an_error(self, tmp_path: Path) -> None:
        assert load_config(None) == SubmitConfig()
        with pytest.raises(ValueError, match="configuration file not found"):
            load_config(tmp_path / "absent.toml")


class TestTemplates:
    def test_the_aastex_template_holds_the_orcid_icon_only(self) -> None:
        assert available_templates() == ["aastex"]

        assert load_config(template_path("aastex")) == SubmitConfig(hold=("orcid-ID.png",))

    def test_init_writes_the_configuration_file(self, tmp_path: Path) -> None:
        project = tmp_path / "paper"
        project.mkdir()

        target, written = init_config(project, "aastex")

        assert (target, written) == (project / CONFIG_FILENAME, True)
        assert load_config(target) == SubmitConfig(hold=("orcid-ID.png",))

    def test_init_leaves_an_existing_file_unchanged(self, tmp_path: Path) -> None:
        # the project's own configuration is the user's work: a template never replaces it
        project = tmp_path / "paper"
        project.mkdir()
        (project / CONFIG_FILENAME).write_text('[submit]\nignore = ["*.bst"]\n', encoding="utf-8")

        target, written = init_config(project, "aastex")

        assert (target, written) == (project / CONFIG_FILENAME, False)
        assert load_config(target) == SubmitConfig(ignore=("*.bst",))

    def test_init_is_idempotent(self, tmp_path: Path) -> None:
        project = tmp_path / "paper"
        project.mkdir()

        init_config(project, "aastex")

        assert init_config(project, "aastex")[1] is False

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

        assert load_config(project / CONFIG_FILENAME) == SubmitConfig(hold=("orcid-ID.png",))
        out = capsys.readouterr().out
        assert out.splitlines() == [
            f"Wrote {project.resolve() / CONFIG_FILENAME}",
            f"Template directory: {templates_dir()}",
        ]

    def test_existing_file_is_reported_left_unchanged(
        self, tmp_path: Path, capsys: pytest.CaptureFixture
    ) -> None:
        project = tmp_path / "paper"
        project.mkdir()
        (project / CONFIG_FILENAME).write_text('[submit]\nignore = ["*.bst"]\n', encoding="utf-8")

        main(["submit", "init", str(project), "-t", "aastex"])

        assert f"Exists, left unchanged: {project.resolve() / CONFIG_FILENAME}" in (
            capsys.readouterr().out
        )
        assert load_config(project / CONFIG_FILENAME) == SubmitConfig(ignore=("*.bst",))

    def test_list_prints_the_templates_and_writes_nothing(
        self, tmp_path: Path, capsys: pytest.CaptureFixture
    ) -> None:
        main(["submit", "init", str(tmp_path), "--list"])

        assert capsys.readouterr().out.splitlines() == [
            f"Template directory: {templates_dir()}",
            "  aastex",
        ]
        assert list(tmp_path.iterdir()) == []

    def test_template_or_list_is_required(self) -> None:
        with pytest.raises(SystemExit):
            main(["submit", "init"])

    def test_missing_project_directory_is_an_error(self, tmp_path: Path) -> None:
        with pytest.raises(SystemExit, match="project directory not found"):
            main(["submit", "init", str(tmp_path / "absent"), "--template", "aastex"])

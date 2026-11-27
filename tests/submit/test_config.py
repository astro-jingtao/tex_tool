"""Tests for the per-project configuration directory lookup."""

from pathlib import Path

from tex_tool.submit.config import COMPILE_METHOD_FILENAME, resolve_config_file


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

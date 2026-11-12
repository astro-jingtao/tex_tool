from pathlib import Path

import pytest

from tex_tool.bib.raw_entries import iter_raw_entries


def _keys(text: str) -> list[str]:
    return [raw.key for raw in iter_raw_entries(text)]


class TestIterRawEntries:
    def test_reports_entries_in_order(self) -> None:
        text = "@article{a1,\n  title = {X}\n}\n\n@book{b2,\n  title = {Y}\n}\n"
        assert _keys(text) == ["a1", "b2"]

    def test_spans_cover_the_whole_block(self) -> None:
        text = "prefix\n@article{a1,\n  title = {X {Y} Z}\n}\nsuffix"
        raw = next(iter_raw_entries(text))
        assert text[raw.start : raw.end] == "@article{a1,\n  title = {X {Y} Z}\n}"
        assert text[raw.key_start : raw.key_end] == "a1"

    def test_at_sign_inside_value_does_not_start_entry(self) -> None:
        text = "@article{a1,\n  note = {mail me @article {nope}}\n}\n"
        assert _keys(text) == ["a1"]

    def test_string_and_preamble_are_skipped(self) -> None:
        text = (
            "@string{apj = {Astrophysical Journal}}\n"
            '@preamble{"\\newcommand{\\x}{y}"}\n'
            "@article{a1,\n  journal = apj\n}\n"
        )
        assert _keys(text) == ["a1"]

    def test_paren_delimited_entry(self) -> None:
        text = "@article(a1,\n  title = {X}\n)\n"
        assert _keys(text) == ["a1"]

    def test_entry_not_at_line_start_is_ignored(self) -> None:
        text = "@article{a1,\n  note = {inline @misc{b2, x} tag}\n}\n"
        assert _keys(text) == ["a1"]

    def test_unclosed_block_raises(self) -> None:
        with pytest.raises(ValueError, match="unclosed"):
            list(iter_raw_entries("@article{a1,\n  title = {X}\n"))

    def test_missing_comma_after_key_raises(self) -> None:
        with pytest.raises(ValueError, match="missing"):
            list(iter_raw_entries("@article{a1 title = {X}}\n"))

    def test_roundtrip_on_file(self, tmp_path: Path) -> None:
        text = (
            "% leading comment\n\n"
            "@article{a1,\n  title = {A}\n}\n\n"
            "@software{soft1,\n  title = {S}\n}\n"
        )
        bib = tmp_path / "refs.bib"
        bib.write_text(text, encoding="utf-8")
        assert _keys(bib.read_text(encoding="utf-8")) == ["a1", "soft1"]

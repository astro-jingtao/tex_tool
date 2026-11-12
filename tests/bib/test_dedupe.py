from pathlib import Path

import pytest

from tex_tool.bib.dedupe import dedupe_file, normalize_doi, plan_doi_removals
from tex_tool.bib.merge_bib import parse_entries, read_entries
from tex_tool.cli import main

A = "@article{a1,\n  title = {Alpha},\n  author = {Doe, Jane},\n  doi = {10.1/abc},\n  year = {2020}\n}\n"
B = "@article{b2,\n  title = {Beta},\n  author = {Roe, Richard},\n  doi = {10.1/xyz},\n  year = {2021}\n}\n"
# same DOI as A, different key, uppercase spelling
A_SAME = A.replace("a1", "a1_copy").replace("10.1/abc", "10.1/ABC")


class TestNormalizeDoi:
    def test_strips_prefixes_case_and_space(self) -> None:
        assert normalize_doi(" https://doi.org/10.1/AbC ") == "10.1/abc"
        assert normalize_doi("doi:10.1/AbC") == "10.1/abc"
        assert normalize_doi("http://dx.doi.org/10.1/AbC") == "10.1/abc"
        assert normalize_doi("10.1/AbC") == "10.1/abc"


class TestPlanDoiRemovals:
    def test_keeps_first_occurrence(self) -> None:
        entries = parse_entries(A + A_SAME)
        assert plan_doi_removals(entries) == {"a1_copy": "a1"}

    def test_no_doi_entries_are_never_removed(self) -> None:
        entries = parse_entries(A + B + A_SAME)
        assert plan_doi_removals(entries) == {"a1_copy": "a1"}

    def test_distinct_dois_are_all_kept(self) -> None:
        entries = parse_entries(A + B)
        assert plan_doi_removals(entries) == {}


class TestDedupeFile:
    def test_removes_later_duplicate_only(self, tmp_path: Path) -> None:
        bib = tmp_path / "refs.bib"
        bib.write_text(A + A_SAME, encoding="utf-8")

        removed = dedupe_file(str(bib))

        assert removed == [("a1_copy", "a1", "10.1/ABC")]
        assert [entry["ID"] for entry in read_entries(str(bib))] == ["a1"]
        assert bib.read_text(encoding="utf-8") == A

    def test_removal_in_the_middle_keeps_neighbors_intact(self, tmp_path: Path) -> None:
        bib = tmp_path / "refs.bib"
        bib.write_text(A + A_SAME + "\n" + B, encoding="utf-8")

        dedupe_file(str(bib))

        assert bib.read_text(encoding="utf-8") == A + B

    def test_removes_all_later_members_of_a_group(self, tmp_path: Path) -> None:
        third = A_SAME.replace("a1_copy", "a1_again")
        bib = tmp_path / "refs.bib"
        bib.write_text(A + A_SAME + third, encoding="utf-8")

        removed = dedupe_file(str(bib))

        assert [keys for keys, _, _ in removed] == ["a1_copy", "a1_again"]
        assert bib.read_text(encoding="utf-8") == A

    def test_dry_run_writes_nothing(self, tmp_path: Path) -> None:
        bib = tmp_path / "refs.bib"
        original = A + A_SAME
        bib.write_text(original, encoding="utf-8")

        removed = dedupe_file(str(bib), dry_run=True)

        assert len(removed) == 1
        assert bib.read_text(encoding="utf-8") == original

    def test_no_duplicates_is_a_noop(self, tmp_path: Path) -> None:
        bib = tmp_path / "refs.bib"
        bib.write_text(A + B, encoding="utf-8")

        assert dedupe_file(str(bib)) == []
        assert bib.read_text(encoding="utf-8") == A + B

    def test_comment_between_entries_is_preserved(self, tmp_path: Path) -> None:
        comment = "% a comment between entries\n"
        bib = tmp_path / "refs.bib"
        bib.write_text(A + comment + A_SAME, encoding="utf-8")

        dedupe_file(str(bib))

        after = bib.read_text(encoding="utf-8")
        assert comment in after
        assert "a1_copy" not in after

    def test_url_prefixed_doi_matches_plain(self, tmp_path: Path) -> None:
        dupl = A_SAME.replace("doi = {10.1/ABC}", "doi = {https://doi.org/10.1/abc}")
        bib = tmp_path / "refs.bib"
        bib.write_text(A + dupl, encoding="utf-8")

        dedupe_file(str(bib))

        assert [entry["ID"] for entry in read_entries(str(bib))] == ["a1"]


class TestDedupeCli:
    def test_removes_and_reports(self, tmp_path: Path, capsys) -> None:
        bib = tmp_path / "refs.bib"
        bib.write_text(A + B + A_SAME, encoding="utf-8")

        main(["bib", "dedupe", str(bib)])

        out = capsys.readouterr().out
        assert "Removed a1_copy (duplicate of a1" in out
        assert "Removed 1 entry." in out

    def test_dry_run_flag(self, tmp_path: Path, capsys) -> None:
        bib = tmp_path / "refs.bib"
        original = A + A_SAME
        bib.write_text(original, encoding="utf-8")

        main(["bib", "dedupe", str(bib), "--dry-run"])

        assert "Would remove a1_copy" in capsys.readouterr().out
        assert bib.read_text(encoding="utf-8") == original

    def test_no_duplicates_message(self, tmp_path: Path, capsys) -> None:
        bib = tmp_path / "refs.bib"
        bib.write_text(A + B, encoding="utf-8")

        main(["bib", "dedupe", str(bib)])

        assert "No duplicate-DOI entries" in capsys.readouterr().out

    def test_missing_file_errors(self, tmp_path: Path) -> None:
        with pytest.raises(SystemExit, match="error"):
            main(["bib", "dedupe", str(tmp_path / "missing.bib")])

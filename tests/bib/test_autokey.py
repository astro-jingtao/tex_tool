from pathlib import Path

import pytest

from tex_tool.bib.autokey import (
    autokey_file,
    clean_latex,
    first_author_last_name,
    plan_key_renames,
    significant_title_words,
)
from tex_tool.bib.merge_bib import parse_entries, read_entries
from tex_tool.cli import main


def entry(key: str, author: str, year: str, title: str) -> str:
    return (
        f"@article{{{key},\n  author = {{{author}}},\n  year = {{{year}}},\n"
        f"  title = {{{title}}}\n}}\n"
    )


class TestCleanLatex:
    def test_accents_fold_to_ascii(self) -> None:
        assert clean_latex("{Garc{\\'i}a}") == "Garcia"
        assert clean_latex('Weizs{\\"a}cker') == "Weizsacker"
        assert clean_latex("Søborg") == "Soborg"

    def test_commands_dropped_and_letter_commands_kept(self) -> None:
        assert clean_latex("\\textbf{bold}") == " bold"
        assert clean_latex("{\\sc ii}").split() == ["ii"]
        assert clean_latex("{\\o}berg") == "oberg"
        assert clean_latex("Stra{\\ss}e") == "Strasse"

    def test_braces_removed(self) -> None:
        assert clean_latex("{Spitzer}") == "Spitzer"


class TestFirstAuthorLastName:
    def test_ads_braced_last_name(self) -> None:
        assert first_author_last_name("{Spitzer}, Lyman, Jr.") == "Spitzer"

    def test_braced_particle_surname(self) -> None:
        assert first_author_last_name('{von Weizs{\\"a}cker}, C.~F.') == "vonWeizsacker"

    def test_collaboration_author(self) -> None:
        assert first_author_last_name("{Planck Collaboration}") == "Planck"
        assert first_author_last_name("{SDSS Collaboration} and {Doe, Jane}") == "SDSS"

    def test_first_last_form(self) -> None:
        assert first_author_last_name("Jean-Luc Picard and Riker, William") == "Picard"

    def test_comma_form_takes_first_part(self) -> None:
        assert first_author_last_name("Doe, Jane and Roe, Richard") == "Doe"

    def test_accented_last_name(self) -> None:
        assert first_author_last_name("Garc{\\'i}a, Ana") == "Garcia"

    def test_hyphenated_surname(self) -> None:
        assert first_author_last_name("{Ballesteros-Paredes}, Javier") == "BallesterosParedes"

    def test_apostrophe_surname(self) -> None:
        assert first_author_last_name("{O'Dell}, C.~R. and {McCullough}, Peter") == "ODell"
        assert first_author_last_name("{Abdurro'uf}") == "Abdurrouf"

    def test_unusable_name_becomes_empty(self) -> None:
        assert first_author_last_name("~") == ""


class TestSignificantTitleWords:
    def test_stopwords_and_series_numbers_skipped(self) -> None:
        words = significant_title_words(
            "The Dynamics of the Interstellar Medium. III. Galactic Distribution."
        )
        assert words == ["Dynamics", "Interstellar", "Medium", "Galactic", "Distribution"]

    def test_math_dropped_and_hyphens_split(self) -> None:
        assert significant_title_words("A $K_S$-band star-forming survey") == [
            "Band",
            "Star",
            "Forming",
            "Survey",
        ]

    def test_acronyms_keep_caps(self) -> None:
        assert significant_title_words("DIG around H{\\sc ii} regions") == [
            "DIG",
            "Around",
            "Regions",
        ]

    def test_single_letters_and_numbers_skipped(self) -> None:
        assert significant_title_words("M31 at 3 mm in 2020") == ["M31", "Mm"]


class TestPlanKeyRenames:
    def test_basic_convention(self) -> None:
        entries = parse_entries(
            entry(
                "1942ApJ....1...1S",
                "{Spitzer}, Lyman",
                "1942",
                "The Dynamics of the Interstellar Medium",
            )
        )
        renames, skipped = plan_key_renames(entries)
        assert renames == [("1942ApJ....1...1S", "Spitzer1942_DynamicsInterstellarMedium")]
        assert skipped == []

    def test_already_conforming_key_is_untouched(self) -> None:
        entries = parse_entries(
            entry(
                "Spitzer1942_DynamicsInterstellar",
                "{Spitzer}, L",
                "1942",
                "The Dynamics of the Interstellar Medium",
            )
        )
        renames, _ = plan_key_renames(entries, words=2)
        assert renames == []

    def test_collision_extends_keywords(self) -> None:
        text = entry("x1", "{Doe}, Jane", "2020", "Alpha Beta Gamma Delta") + entry(
            "x2", "{Doe}, John", "2020", "Alpha Beta Gamma Epsilon"
        )
        renames, _ = plan_key_renames(parse_entries(text))
        assert renames == [
            ("x1", "Doe2020_AlphaBetaGamma"),
            ("x2", "Doe2020_AlphaBetaGammaEpsilon"),
        ]

    def test_identical_papers_get_year_letter(self) -> None:
        text = entry("x1", "{Doe}, Jane", "2020", "Alpha Beta") + entry(
            "x2", "{Doe}, Jane", "2020", "Alpha Beta"
        )
        renames, _ = plan_key_renames(parse_entries(text))
        assert renames == [("x1", "Doe2020_AlphaBeta"), ("x2", "Doe2020a_AlphaBeta")]

    def test_missing_fields_are_skipped_with_reason(self) -> None:
        no_year = "@article{x1,\n  author = {{Doe}, Jane},\n  title = {Alpha Beta}\n}\n"
        no_author = "@article{x2,\n  year = {2020},\n  title = {Alpha Beta}\n}\n"
        renames, skipped = plan_key_renames(parse_entries(no_year + no_author))
        assert renames == []
        assert skipped == [("x1", "no year"), ("x2", "no usable author name")]

    def test_duplicate_ids_raise(self) -> None:
        twice = entry("x1", "{Doe}, Jane", "2020", "Alpha Beta") * 2
        with pytest.raises(ValueError, match="duplicate entry key"):
            plan_key_renames(parse_entries(twice))

    def test_skipped_entry_holds_its_old_key(self) -> None:
        no_year = "@article{Doe2020_AlphaBeta,\n  author = {{Doe}, Jane},\n  title = {Alpha}\n}\n"
        good = entry("x1", "{Doe}, Jane", "2020", "Alpha Beta Gamma")
        renames, skipped = plan_key_renames(parse_entries(no_year + good))
        assert skipped == [("Doe2020_AlphaBeta", "no year")]
        # the taken key forces the good entry to extend its keywords
        assert renames == [("x1", "Doe2020_AlphaBetaGamma")]


class TestAutokeyFile:
    def test_rewrites_only_entry_heads(self, tmp_path: Path) -> None:
        original = (
            "% file header\n\n"
            + entry(
                "1942ApJ....1...1S",
                "{Spitzer}, Lyman",
                "1942",
                "The Dynamics of the Interstellar Medium",
            )
            + "\n"
            + entry("1950other", "{Taylor}, G.", "1950", "A Blast Wave")
        )
        bib = tmp_path / "refs.bib"
        bib.write_text(original, encoding="utf-8")

        renames, _ = autokey_file(str(bib))

        assert renames == [
            ("1942ApJ....1...1S", "Spitzer1942_DynamicsInterstellarMedium"),
            ("1950other", "Taylor1950_BlastWave"),
        ]
        after = bib.read_text(encoding="utf-8")
        assert after.startswith("% file header\n\n")
        assert "  title = {The Dynamics of the Interstellar Medium}\n}" in after
        assert [e["ID"] for e in read_entries(str(bib))] == [
            "Spitzer1942_DynamicsInterstellarMedium",
            "Taylor1950_BlastWave",
        ]

    def test_dry_run_writes_nothing(self, tmp_path: Path) -> None:
        original = entry("x1", "{Doe}, Jane", "2020", "Alpha Beta")
        bib = tmp_path / "refs.bib"
        bib.write_text(original, encoding="utf-8")

        renames, _ = autokey_file(str(bib), dry_run=True)

        assert renames == [("x1", "Doe2020_AlphaBeta")]
        assert bib.read_text(encoding="utf-8") == original

    def test_rerun_is_a_noop(self, tmp_path: Path) -> None:
        bib = tmp_path / "refs.bib"
        bib.write_text(entry("x1", "{Doe}, Jane", "2020", "Alpha Beta"), encoding="utf-8")
        autokey_file(str(bib))
        after_first = bib.read_text(encoding="utf-8")

        renames, _ = autokey_file(str(bib))

        assert renames == []
        assert bib.read_text(encoding="utf-8") == after_first


class TestAutokeyCli:
    def test_renames_and_reports(self, tmp_path: Path, capsys) -> None:
        bib = tmp_path / "refs.bib"
        bib.write_text(entry("x1", "{Doe}, Jane", "2020", "Alpha Beta"), encoding="utf-8")

        main(["bib", "autokey", str(bib)])

        out = capsys.readouterr().out
        assert "Renamed x1 -> Doe2020_AlphaBeta" in out
        assert "Renamed 1 key(s), skipped 0." in out
        assert [e["ID"] for e in read_entries(str(bib))] == ["Doe2020_AlphaBeta"]

    def test_words_option(self, tmp_path: Path) -> None:
        bib = tmp_path / "refs.bib"
        bib.write_text(entry("x1", "{Doe}, Jane", "2020", "Alpha Beta Gamma"), encoding="utf-8")

        main(["bib", "autokey", str(bib), "--words", "2"])

        assert [e["ID"] for e in read_entries(str(bib))] == ["Doe2020_AlphaBeta"]

    def test_dry_run_flag(self, tmp_path: Path, capsys) -> None:
        original = entry("x1", "{Doe}, Jane", "2020", "Alpha Beta")
        bib = tmp_path / "refs.bib"
        bib.write_text(original, encoding="utf-8")

        main(["bib", "autokey", str(bib), "--dry-run"])

        assert "Would rename x1 -> Doe2020_AlphaBeta" in capsys.readouterr().out
        assert bib.read_text(encoding="utf-8") == original

"""Tests for the file-retention decision: the pattern lists, the plan, its application."""

from pathlib import Path

import pytest

from tex_tool.submit.retention import (
    BBL,
    CLASS,
    FIGURE,
    HOLD,
    MAIN,
    KeptFile,
    RetentionPlan,
    apply_retention,
    describe,
    inventory,
    parse_patterns,
    plan_retention,
)

TEXT = r"""\documentclass[twocolumn]{aastex701}
\graphicspath{{./}{figures/}}
\begin{document}
\includegraphics{fig1.pdf}
\includegraphics[width=\textwidth]{plots/fig2}
\includegraphics*{schemes/logo.png}
\includegraphics{schemes/diagram}
\end{document}
"""
PROJECT = [
    "Makefile",
    "aastex701.cls",
    "article.cls",
    "figures/fig1.pdf",
    "figures/unused.pdf",
    "main.bbl",
    "main.tex",
    "orcid-ID.png",
    "plots/fig2.pdf",
    "refs.bib",
    "schemes/diagram.eps",
    "schemes/logo.png",
]
AUTO_DISCOVERED = {
    "main.tex": MAIN,
    "figures/fig1.pdf": FIGURE,
    "plots/fig2.pdf": FIGURE,
    "schemes/diagram.eps": FIGURE,
    "schemes/logo.png": FIGURE,
    "aastex701.cls": CLASS,
    "main.bbl": BBL,
}


def plan(
    text: str = TEXT, bbl_required: bool = True, hold: str = "", ignore: str = ""
) -> RetentionPlan:
    """Plan PROJECT with list files of the given content."""
    return plan_retention(
        PROJECT,
        "main.tex",
        text,
        bbl_required,
        hold=parse_patterns(hold, "hold.txt"),
        ignore=parse_patterns(ignore, "ignore.txt"),
    )


def origins(result: RetentionPlan) -> dict[str, str]:
    return {kept.path: kept.origin for kept in result.kept}


class TestParsePatterns:
    def test_each_line_is_a_pattern_comments_and_blanks_skip(self) -> None:
        patterns = parse_patterns("# a comment\n\nMakefile\n  *.bst  \n", "hold.txt")

        assert [pattern.text for pattern in patterns] == ["Makefile", "*.bst"]

    def test_only_comments_give_no_patterns(self) -> None:
        assert parse_patterns("# nothing held\n\n", "hold.txt") == ()

    def test_glob_matches_the_whole_path_and_crosses_slashes(self) -> None:
        star, name = parse_patterns("*.pdf\nfig1.pdf\n", "hold.txt")

        assert star.matches("figures/fig1.pdf")
        assert star.matches("fig1.pdf")
        assert not star.matches("figures/fig1.png")
        assert name.matches("fig1.pdf")
        assert not name.matches("figures/fig1.pdf")

    def test_regex_is_searched_in_the_path(self) -> None:
        prefix, word = parse_patterns("re:^old/\nre:orcid\n", "hold.txt")

        assert prefix.matches("old/2023/x.pdf")
        assert not prefix.matches("to_submit/old/x.pdf")
        assert word.matches("orcid-ID.png")

    def test_matching_is_case_sensitive(self) -> None:
        (pattern,) = parse_patterns("orcid-ID.png\n", "hold.txt")

        assert not pattern.matches("orcid-id.png")

    def test_invalid_regex_is_an_error_naming_the_line(self) -> None:
        with pytest.raises(ValueError, match=r"hold.txt, line 2: invalid regular expression"):
            parse_patterns("Makefile\nre:([\n", "hold.txt")


class TestPlanRetention:
    def test_auto_discovered_content(self) -> None:
        result = plan()

        assert origins(result) == AUTO_DISCOVERED
        assert result.dropped == [
            "Makefile",
            "article.cls",
            "figures/unused.pdf",
            "orcid-ID.png",
            "refs.bib",
        ]
        assert result.ignored == []
        assert result.unmatched == []

    def test_bbl_ships_whenever_present(self) -> None:
        assert origins(plan(bbl_required=False))["main.bbl"] == BBL

    def test_only_the_class_named_by_documentclass_ships(self) -> None:
        # article.cls sits at the root, but the document names aastex701
        assert origins(plan(TEXT.replace("{aastex701}", "{revtex4-2}"))).get("article.cls") is None
        assert origins(plan("\\documentclass{revtex4-2}\n")) == {
            "main.tex": MAIN,
            "main.bbl": BBL,
        }
        assert origins(plan("\\documentclass{article}\n"))["article.cls"] == CLASS

    def test_hold_adds_files(self) -> None:
        result = plan(hold="Makefile\nre:orcid\n")

        assert origins(result)["Makefile"] == HOLD
        assert origins(result)["orcid-ID.png"] == HOLD
        assert "refs.bib" not in origins(result)

    def test_ignore_removes_auto_discovered_and_held_files(self) -> None:
        result = plan(hold="Makefile\n", ignore="aastex701.cls\nre:^figures/\n")

        assert origins(result) == {
            "main.tex": MAIN,
            "plots/fig2.pdf": FIGURE,
            "schemes/diagram.eps": FIGURE,
            "schemes/logo.png": FIGURE,
            "main.bbl": BBL,
            "Makefile": HOLD,
        }
        assert [(rel, pattern.text) for rel, pattern in result.ignored] == [
            ("aastex701.cls", "aastex701.cls"),
            ("figures/fig1.pdf", "re:^figures/"),
            ("figures/unused.pdf", "re:^figures/"),
        ]
        assert result.dropped == ["article.cls", "orcid-ID.png", "refs.bib"]

    def test_ignore_cannot_remove_the_main_file(self) -> None:
        with pytest.raises(ValueError, match=r"removes main\.tex, which the submission needs"):
            plan(ignore="main.tex\n")

    def test_ignore_cannot_remove_the_bbl_a_bibliography_needs(self) -> None:
        with pytest.raises(ValueError, match=r"removes main\.bbl, which the submission needs"):
            plan(ignore="*.bbl\n")

        assert "main.bbl" not in origins(plan(bbl_required=False, ignore="*.bbl\n"))

    def test_unmatched_patterns_are_noted(self) -> None:
        result = plan(hold="nope\n", ignore="also-nope\n")

        assert [(kind, pattern.text) for kind, pattern in result.unmatched] == [
            (HOLD, "nope"),
            ("ignore", "also-nope"),
        ]


class TestApplyRetention:
    def test_reduces_the_tree_and_copies_missing_kept_files(self, tmp_path: Path) -> None:
        stage, tree = tmp_path / "stage", tmp_path / "tree"
        for rel in ("a.txt", "b.txt", "c/d.txt", "c/e.bin", "f/g.txt", "new/h.txt"):
            (stage / rel).parent.mkdir(parents=True, exist_ok=True)
            (stage / rel).write_text("stage " + rel, encoding="utf-8")
        for rel in ("a.txt", "b.txt", "c/d.txt", "c/e.bin", "f/g.txt"):
            (tree / rel).parent.mkdir(parents=True, exist_ok=True)
            (tree / rel).write_text("tree " + rel, encoding="utf-8")
        plan = RetentionPlan(
            kept=[KeptFile(rel, MAIN) for rel in ("a.txt", "c/d.txt", "f/g.txt", "new/h.txt")]
        )

        copied = apply_retention(stage, tree, plan)

        assert copied == ["new/h.txt"]
        assert sorted(
            path.relative_to(tree).as_posix() for path in tree.rglob("*") if path.is_file()
        ) == ["a.txt", "c/d.txt", "f/g.txt", "new/h.txt"]
        assert not (tree / "c" / "e.bin").exists()
        assert (tree / "a.txt").read_text(encoding="utf-8") == "tree a.txt"  # processed copy kept
        assert (tree / "new" / "h.txt").read_text(encoding="utf-8") == "stage new/h.txt"


class TestDescribe:
    def test_lines_name_the_sources_and_what_stayed_behind(self) -> None:
        lines = describe(plan(hold="Makefile\norcid-ID.png\n", ignore="re:^figures/unused\n"))

        assert lines == [
            "Files kept: 9 — 4 figure(s), class aastex701.cls, bbl main.bbl, "
            "held Makefile, orcid-ID.png",
            "Not shipped, project root: article.cls, refs.bib",
            "Ignored — figures/unused.pdf (re:^figures/unused)",
        ]

    def test_nothing_left_behind_and_unmatched_patterns(self) -> None:
        result = plan_retention(
            ["main.tex", "main.bbl"],
            "main.tex",
            "\\documentclass{article}\n",
            bbl_required=True,
            hold=parse_patterns("nope\n", "hold.txt"),
        )

        assert describe(result) == [
            "Files kept: 2 — no figures, bbl main.bbl",
            "Not shipped: nothing — every project file ships.",
            "Note: hold pattern matches no project file: nope",
        ]

    def test_stayed_behind_files_are_grouped(self) -> None:
        paths = ["main.tex", "tables.tex", "notes.txt", "old/a.pdf", "old/b.tex", "figs/c.png"]

        lines = describe(plan_retention(paths, "main.tex", "", bbl_required=False))

        assert lines == [
            "Files kept: 1 — no figures",
            "Not shipped, project root: notes.txt",
            "Not shipped, other .tex files (inlined when referenced): tables.tex",
            "Not shipped, subdirectories: figs/ (1), old/ (2)",
        ]


class TestInventory:
    def test_build_artifacts_are_not_project_files(self, tmp_path: Path) -> None:
        for name in ("main.tex", "main.bbl", "main.pdf", "tables.aux", "sub/other.log", "x.pdf"):
            (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
            (tmp_path / name).write_bytes(b"x")

        assert inventory(tmp_path) == ["main.bbl", "main.pdf", "main.tex", "x.pdf"]

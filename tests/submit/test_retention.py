"""Tests for the file-retention decision: the pattern lists, the plan, its application."""

from pathlib import Path

import pytest

from tex_tool.submit.retention import (
    BBL,
    CLASS,
    FIGURE,
    HOLD,
    INPUT,
    MAIN,
    PACKAGE,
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
# Texts of the fixture's class file: it requires a package TeX supplies, so
# the scan through it finds nothing of the project.
SOURCES = {"aastex701.cls": "\\RequirePackage{natbib}\n"}
AUTO_DISCOVERED = {
    "main.tex": MAIN,
    "figures/fig1.pdf": FIGURE,
    "plots/fig2.pdf": FIGURE,
    "schemes/diagram.eps": FIGURE,
    "schemes/logo.png": FIGURE,
    "aastex701.cls": CLASS,
    "main.bbl": BBL,
}


def read_project(rel: str) -> str:
    """The text of project file *rel* in the fixture."""
    return SOURCES.get(rel, "")


def plan(
    text: str = TEXT, bbl_required: bool = True, hold: str = "", ignore: str = ""
) -> RetentionPlan:
    """Plan PROJECT with list files of the given content."""
    return plan_retention(
        PROJECT,
        "main.tex",
        text,
        bbl_required,
        read_file=read_project,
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


class TestDependencyFiles:
    """Classes and packages the document names, and what those files name in turn."""

    DEPENDENCY_TEXT = r"""\documentclass[twocolumn]{aastex701}
\bibliographystyle{aasjournal}
\usepackage{amsmath}
\usepackage[margin=1in]{mymac, styles/aux}
\RequirePackageWithOptions{fontspec}
\begin{document}
x
\end{document}
"""
    # aastex701.cls loads a base class and a TeX-supplied package; mymac.sty
    # requires a leaf package, inputs a .def file, and probes a \jobname file
    # (a macro name, not a file name); styles/aux.sty requires mymac back (a
    # cycle); basecls.cls inputs a .cfg that requires one more package
    DEPENDENCY_SOURCES = {
        "aastex701.cls": "\\LoadClassWithOptions{basecls}\n\\RequirePackage{natbib}\n",
        "base-settings.cfg": "\\RequirePackage{cfgpkg}\n",
        "basecls.cls": "\\RequirePackage{leaf}\n\\input{base-settings.cfg}\n",
        "cfgpkg.sty": "\\ProvidesPackage{cfgpkg}\n",
        "leaf.sty": "\\ProvidesPackage{leaf}\n",
        "mymac.def": "\\def\\mymacro{x}\n",
        "mymac.sty": (
            "\\ProvidesPackage{mymac}\n\\RequirePackage[options]{leaf}\n"
            "\\input{mymac.def}\n\\InputIfFileExists{\\jobname.rty}{}{}\n"
        ),
        "styles/aux.sty": "\\ProvidesPackage{aux}\n\\RequirePackage{mymac,graphicx}\n",
    }
    DEPENDENCY_PROJECT = [
        "aasjournal.bst",
        "article.cls",
        "main.tex",
        "oldstyle.sty",
        *DEPENDENCY_SOURCES,
    ]

    def plan_dependencies(self, ignore: str = "") -> RetentionPlan:
        return plan_retention(
            self.DEPENDENCY_PROJECT,
            "main.tex",
            self.DEPENDENCY_TEXT,
            bbl_required=False,
            read_file=lambda rel: self.DEPENDENCY_SOURCES.get(rel, ""),
            ignore=parse_patterns(ignore, "ignore.txt"),
        )

    def test_classes_packages_and_inputs_are_followed_recursively(self) -> None:
        result = self.plan_dependencies()

        # amsmath, fontspec, natbib, graphicx are TeX-supplied: nothing to ship
        assert origins(result) == {
            "main.tex": MAIN,
            "aastex701.cls": CLASS,
            "basecls.cls": CLASS,
            "mymac.sty": PACKAGE,
            "styles/aux.sty": PACKAGE,
            "leaf.sty": PACKAGE,
            "cfgpkg.sty": PACKAGE,
            "mymac.def": INPUT,
            "base-settings.cfg": INPUT,
        }
        # the .bst only bibtex would read, an unnamed class, an unnamed style
        assert result.dropped == ["aasjournal.bst", "article.cls", "oldstyle.sty"]
        assert describe(result) == [
            "Files kept: 9 — no figures, class aastex701.cls, class basecls.cls, "
            "package mymac.sty, package styles/aux.sty, package leaf.sty, package cfgpkg.sty, "
            "input mymac.def, input base-settings.cfg",
            "Not shipped, project root: aasjournal.bst, article.cls, oldstyle.sty",
        ]

    def test_names_resolve_ignoring_case(self) -> None:
        text = "\\documentclass{AAS-TEX}\n\\usepackage{MyMac}\n"
        paths = ["main.tex", "aas-tex.cls", "mymac.sty"]

        result = plan_retention(paths, "main.tex", text, False, read_file=read_project)

        assert origins(result) == {
            "main.tex": MAIN,
            "aas-tex.cls": CLASS,
            "mymac.sty": PACKAGE,
        }

    def test_an_input_name_gets_its_tex_extension(self) -> None:
        sources = {"base.cls": "\\input{settings}\n"}
        paths = ["main.tex", "base.cls", "settings.tex"]

        result = plan_retention(
            paths,
            "main.tex",
            "\\documentclass{base}\n",
            False,
            read_file=lambda rel: sources.get(rel, ""),
        )

        assert origins(result)["settings.tex"] == INPUT

    def test_the_main_texts_inputs_are_not_followed(self) -> None:
        # latexpand inlined them: the compile does not read the file again
        paths = ["main.tex", "tables.tex", "aastex701.cls"]
        text = "\\documentclass{aastex701}\n\\input{tables}\n"

        result = plan_retention(paths, "main.tex", text, False, read_file=read_project)

        assert origins(result) == {"main.tex": MAIN, "aastex701.cls": CLASS}
        assert result.dropped == ["tables.tex"]

    def test_ignore_removes_a_package_and_what_only_it_named(self) -> None:
        result = self.plan_dependencies(ignore="mymac.sty\n")

        assert [(rel, pattern.text) for rel, pattern in result.ignored] == [
            ("mymac.sty", "mymac.sty")
        ]
        assert "mymac.def" not in origins(result)  # named by mymac.sty alone
        assert "mymac.def" in result.dropped
        assert "leaf.sty" in origins(result)  # basecls.cls still names it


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
            read_file=read_project,
            hold=parse_patterns("nope\n", "hold.txt"),
        )

        assert describe(result) == [
            "Files kept: 2 — no figures, bbl main.bbl",
            "Not shipped: nothing — every project file ships.",
            "Note: hold pattern matches no project file: nope",
        ]

    def test_stayed_behind_files_are_grouped(self) -> None:
        paths = ["main.tex", "tables.tex", "notes.txt", "old/a.pdf", "old/b.tex", "figs/c.png"]

        lines = describe(
            plan_retention(paths, "main.tex", "", bbl_required=False, read_file=read_project)
        )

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

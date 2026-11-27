"""Tests for figure references: resolution and flattening."""

from pathlib import Path

import pytest

from tex_tool.submit.figs import FigureReferences, flatten_figures


class TestFigureReferences:
    def test_explicit_and_extensionless_arguments(self) -> None:
        references = FigureReferences(
            "\\includegraphics[width=1in]{figs/fig1.pdf}\n\\includegraphics{./plots/fig2}\n"
        )

        assert references.resolving_argument("figs/fig1.pdf") == "figs/fig1.pdf"
        assert references.resolving_argument("plots/fig2.pdf") == "plots/fig2"
        assert references.resolving_argument("plots/fig2.png") == "plots/fig2"
        assert references.resolving_argument("figs/fig1.png") is None  # extension differs

    def test_bare_argument_resolves_through_graphicspath_only(self) -> None:
        references = FigureReferences("\\graphicspath{{./}{figures/}}\n\\includegraphics{fig1}\n")

        assert references.resolving_argument("figures/fig1.pdf") == "fig1"
        assert references.resolving_argument("fig1.pdf") == "fig1"
        assert references.resolving_argument("online_figures/fig1.pdf") is None

    def test_directory_argument_resolves_through_graphicspath(self) -> None:
        # every graphicspath directory is tried in front of any argument, and
        # the working directory always counts among them
        references = FigureReferences("\\graphicspath{{figures/}}\n\\includegraphics{sub/fig1}\n")

        assert references.resolving_argument("figures/sub/fig1.pdf") == "sub/fig1"
        assert references.resolving_argument("sub/fig1.pdf") == "sub/fig1"
        assert references.resolving_argument("other/sub/fig1.pdf") is None

    def test_star_form_is_a_figure_command(self) -> None:
        references = FigureReferences("\\includegraphics*[viewport=0 0 10 10]{figs/fig1.pdf}\n")

        assert references.resolving_argument("figs/fig1.pdf") == "figs/fig1.pdf"

    def test_aastex_macros_are_figure_commands(self) -> None:
        references = FigureReferences(
            "\\plottwo{figs/a.pdf}{figs/b.pdf}\n\\rotatefig{90}{figs/c.pdf}{1in}{cap}\n"
            "\\fig{figs/d.pdf}{1in}{a caption naming figs/e.pdf}\n"
        )

        assert [
            rel
            for rel in ("figs/a.pdf", "figs/b.pdf", "figs/c.pdf", "figs/d.pdf")
            if references.resolving_argument(rel) is not None
        ] == [
            "figs/a.pdf",
            "figs/b.pdf",
            "figs/c.pdf",
            "figs/d.pdf",
        ]
        assert references.resolving_argument("figs/e.pdf") is None  # a caption is no argument

    def test_matching_ignores_case(self) -> None:
        references = FigureReferences("\\includegraphics{Figs/Fig1.PDF}\n")

        assert references.resolving_argument("figs/fig1.pdf") == "Figs/Fig1.PDF"

    def test_no_figure_command_resolves_nothing(self) -> None:
        assert FigureReferences("plain text\n").resolving_argument("fig1.pdf") is None


def make_tree(tmp_path: Path, main: str) -> Path:
    tree = tmp_path / "out"
    (tree / "figs").mkdir(parents=True)
    (tree / "main.tex").write_text(main, encoding="utf-8")
    (tree / "figs" / "fig1.pdf").write_bytes(b"%PDF-one")
    return tree


class TestFlattenFigures:
    def test_moves_and_rewrites_explicit_paths(self, tmp_path: Path) -> None:
        tree = make_tree(tmp_path, "\\includegraphics[width=1in]{figs/fig1.pdf}\n")

        log = flatten_figures(tree, "main.tex")

        assert (tree / "fig1.pdf").read_bytes() == b"%PDF-one"
        assert not (tree / "figs").exists()
        assert (tree / "main.tex").read_text(encoding="utf-8") == (
            "\\includegraphics[width=1in]{fig1.pdf}\n"
        )
        assert log == ["moved figs/fig1.pdf -> fig1.pdf"]

    def test_rewrites_extensionless_reference(self, tmp_path: Path) -> None:
        tree = make_tree(tmp_path, "\\includegraphics{./figs/fig1}\n")

        flatten_figures(tree, "main.tex")

        assert "\\includegraphics{fig1}" in (tree / "main.tex").read_text(encoding="utf-8")

    def test_rewrites_star_form_reference(self, tmp_path: Path) -> None:
        tree = make_tree(tmp_path, "\\includegraphics*[viewport=0 0 10 10]{figs/fig1.pdf}\n")

        flatten_figures(tree, "main.tex")

        assert "\\includegraphics*[viewport=0 0 10 10]{fig1.pdf}" in (tree / "main.tex").read_text(
            encoding="utf-8"
        )

    def test_bare_reference_via_graphicspath(self, tmp_path: Path) -> None:
        tree = make_tree(tmp_path, "\\graphicspath{{figs/}{other/}}\n\\includegraphics{fig1}\n")
        (tree / "other").mkdir()

        flatten_figures(tree, "main.tex")

        text = (tree / "main.tex").read_text(encoding="utf-8")
        assert "\\graphicspath{{other/}}" in text
        assert "\\includegraphics{fig1}" in text

    def test_graphicspath_dropped_when_emptied(self, tmp_path: Path) -> None:
        tree = make_tree(tmp_path, "\\graphicspath{{figs/}}\n\\includegraphics{fig1}\n")

        flatten_figures(tree, "main.tex")

        text = (tree / "main.tex").read_text(encoding="utf-8")
        assert "graphicspath" not in text

    def test_graphicspath_dropped_when_only_cwd_remains(self, tmp_path: Path) -> None:
        # the real-paper shape: {./}{figures/} with figures/ emptied by the move
        tree = make_tree(tmp_path, "\\graphicspath{{./}{figs/}}\n\\includegraphics{fig1}\n")

        flatten_figures(tree, "main.tex")

        text = (tree / "main.tex").read_text(encoding="utf-8")
        assert "graphicspath" not in text  # {./} alone states the default

    def test_no_images_leaves_everything_untouched(self, tmp_path: Path) -> None:
        tree = tmp_path / "out"
        tree.mkdir()
        (tree / "main.tex").write_text("\\includegraphics{fig1.pdf}\n", encoding="utf-8")
        (tree / "fig1.pdf").write_bytes(b"%PDF-root")

        assert flatten_figures(tree, "main.tex") == []
        assert (tree / "fig1.pdf").read_bytes() == b"%PDF-root"

    def test_non_image_files_keep_their_directory(self, tmp_path: Path) -> None:
        tree = make_tree(tmp_path, "\\includegraphics{figs/fig1.pdf}\n")
        (tree / "figs" / "notes.txt").write_text("keep", encoding="utf-8")

        flatten_figures(tree, "main.tex")

        assert (tree / "figs" / "notes.txt").read_text(encoding="utf-8") == "keep"

    def test_root_name_collision_is_an_error(self, tmp_path: Path) -> None:
        tree = make_tree(tmp_path, "\\includegraphics{figs/fig1.pdf}\n")
        (tree / "fig1.pdf").write_bytes(b"%PDF-already-at-root")

        with pytest.raises(ValueError, match="collision at the root"):
            flatten_figures(tree, "main.tex")

    def test_stem_collision_across_directories_is_an_error(self, tmp_path: Path) -> None:
        tree = make_tree(tmp_path, "\\includegraphics{figs/fig1.pdf}\n")
        (tree / "plots").mkdir()
        (tree / "plots" / "fig1.png").write_bytes(b"PNG")

        with pytest.raises(ValueError, match="stem collision"):
            flatten_figures(tree, "main.tex")
        # nothing moved on the error path
        assert (tree / "figs" / "fig1.pdf").exists()
        assert (tree / "plots" / "fig1.png").exists()

    def test_same_stem_same_directory_is_fine(self, tmp_path: Path) -> None:
        tree = make_tree(tmp_path, "\\includegraphics{figs/fig1.pdf}\n")
        (tree / "figs" / "fig1.png").write_bytes(b"PNG")

        flatten_figures(tree, "main.tex")

        assert (tree / "fig1.pdf").exists()
        assert (tree / "fig1.png").exists()

    def test_only_references_matching_moved_files_are_rewritten(self, tmp_path: Path) -> None:
        # References to paths that are not moved files stay untouched — the
        # rewrite is a match against the moved set, never a blanket rewrite.
        tree = make_tree(
            tmp_path,
            "\\includegraphics{figs/fig1.pdf}\n"
            "\\includegraphics{figs/missing.pdf}\n"
            "\\includegraphics{other/fig1.pdf}\n",
        )

        flatten_figures(tree, "main.tex")

        text = (tree / "main.tex").read_text(encoding="utf-8")
        assert "\\includegraphics{fig1.pdf}" in text  # the moved file: rewritten
        assert "\\includegraphics{figs/missing.pdf}" in text  # never moved: kept
        assert "\\includegraphics{other/fig1.pdf}" in text  # not a moved path: kept

    def test_aastex_plot_macros_are_rewritten(self, tmp_path: Path) -> None:
        tree = make_tree(
            tmp_path,
            "\\plotone{figs/fig1.pdf}\n"
            "\\plotfiddle{figs/fig1.pdf}{1in}{0}{0.5}{0in}{0in}{0pt}\n"
            "\\fig{figs/fig1.pdf}{0.3\\textwidth}{(a) \\emph{top} panel}\n"
            "\\rotatefig{90}{figs/fig1.pdf}{0.3\\textwidth}{(b) rotated}\n",
        )

        flatten_figures(tree, "main.tex")

        text = (tree / "main.tex").read_text(encoding="utf-8")
        assert "\\plotone{fig1.pdf}" in text
        assert "\\plotfiddle{fig1.pdf}{1in}{0}{0.5}{0in}{0in}{0pt}" in text
        assert "\\fig{fig1.pdf}{0.3\\textwidth}{(a) \\emph{top} panel}" in text
        assert "\\rotatefig{90}{fig1.pdf}{0.3\\textwidth}{(b) rotated}" in text

    def test_aastex_plottwo_rewrites_both_arguments(self, tmp_path: Path) -> None:
        tree = make_tree(tmp_path, "\\plottwo{figs/fig1.pdf}{figs/fig1.pdf}\n")

        flatten_figures(tree, "main.tex")

        assert "\\plottwo{fig1.pdf}{fig1.pdf}" in (tree / "main.tex").read_text(encoding="utf-8")

    def test_aastex_macros_without_moved_reference_are_untouched(self, tmp_path: Path) -> None:
        tree = make_tree(
            tmp_path,
            "\\plotone{fig1.pdf}\n"  # bare name via graphicspath: stays bare
            "\\fig{schema/flow.pdf}{0.3\\textwidth}{(a) not an image}\n",
        )

        flatten_figures(tree, "main.tex")

        text = (tree / "main.tex").read_text(encoding="utf-8")
        assert "\\plotone{fig1.pdf}" in text
        assert "\\fig{schema/flow.pdf}{0.3\\textwidth}{(a) not an image}" in text

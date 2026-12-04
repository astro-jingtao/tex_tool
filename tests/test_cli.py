import pytest

from tex_tool.cli import build_parser


class TestTree:
    def test_every_command_parses(self, tmp_path) -> None:
        samples = [
            ["bib", "merge", "-f", str(tmp_path)],
            ["bib", "add", "refs.bib", "--file", "src.bib"],
            ["bib", "rename", "refs.bib", "a", "b"],
            ["bib", "search", "quasar"],
            ["clean", "main.tex"],
            ["submit", "run", str(tmp_path)],
            [
                "submit",
                "run",
                str(tmp_path),
                "--verify",
                "--no-flatten-figures",
                "--no-strip-unused-macros",
                "--no-keep-pdf",
                "--target",
                "aas",
                "--hold",
                '["orcid-ID.png", "*.bst"]',
                "--ignore",
                "[]",
                "--compile-method",
                '["pdflatex %DOC%.tex"]',
            ],
            ["submit", "init", str(tmp_path), "--template", "aastex"],
            ["submit", "init", "--list"],
            ["dict", "merge", "a.txt", "b.txt"],
            ["dict", "new-command", "-i", "nc.tex"],
            ["abstract", "main.tex"],
        ]
        for argv in samples:
            args = build_parser().parse_args(argv)
            assert callable(args.func)

    def test_missing_group_errors(self) -> None:
        with pytest.raises(SystemExit):
            build_parser().parse_args([])

    def test_group_without_command_errors(self) -> None:
        for argv in (["bib"], ["submit"]):
            with pytest.raises(SystemExit):
                build_parser().parse_args(argv)

    def test_submit_takes_no_positional_on_the_group(self) -> None:
        # the project directory belongs to `run`: the group alone rejects it
        with pytest.raises(SystemExit):
            build_parser().parse_args(["submit", "paper"])

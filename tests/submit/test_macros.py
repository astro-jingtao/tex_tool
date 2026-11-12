from tex_tool.submit.macros import find_definitions, scan_unused, strip_unused

DOC = (
    "\\documentclass{article}\n"
    "\\newcommand{\\used}{USED}\n"
    "\\newcommand{\\unusedone}{X}\n"
    "\\renewcommand\\unusedtwo{Y}\n"
    "\\def\\unusedthree{Z}\n"
    "\\newcommand{\\usedargs}[2][d]{#1 #2}\n"
    "\\begin{document}\n"
    "\\used{} and \\usedargs[a]{b} and \\used.\n"
    "\\end{document}\n"
)


class TestFindDefinitions:
    def test_finds_all_heads_and_names(self) -> None:
        definitions, unparsed = find_definitions(DOC)
        names = {d.name for d in definitions}
        assert names == {"used", "unusedone", "unusedtwo", "unusedthree", "usedargs"}
        assert unparsed == 0

    def test_spans_cover_the_full_definition(self) -> None:
        text = "\\newcommand{\\foo}{a\\{b}after\n"
        definitions, _ = find_definitions(text)
        assert len(definitions) == 1
        assert definitions[0].name == "foo"
        assert text[definitions[0].start : definitions[0].end] == "\\newcommand{\\foo}{a\\{b}"

    def test_def_with_parameters(self) -> None:
        text = "\\def\\sep#1{--#1--}\n\\sep{x}\n"
        definitions, _ = find_definitions(text)
        assert definitions[0].name == "sep"
        assert text[definitions[0].start : definitions[0].end] == "\\def\\sep#1{--#1--}"


class TestScanUnused:
    def test_reports_unused_and_keeps_used(self) -> None:
        report = scan_unused(DOC)
        assert report.unused == ["unusedone", "unusedthree", "unusedtwo"]
        assert report.stripping_allowed

    def test_use_inside_another_definition_counts(self) -> None:
        text = "\\newcommand{\\a}{x}\n\\newcommand{\\b}{\\a}\n\\b\n"
        report = scan_unused(text)
        assert report.unused == []

    def test_csname_disables_stripping(self) -> None:
        text = "\\newcommand{\\unused}{x}\n\\csname foo\\endcsname\n"
        report = scan_unused(text)
        assert report.unused == ["unused"]
        assert report.csname_present
        assert not report.stripping_allowed

    def test_prefix_names_do_not_count_as_use(self) -> None:
        text = "\\newcommand{\\sun}{x}\n\\sundry\n"
        report = scan_unused(text)
        assert report.unused == ["sun"]


class TestStripUnused:
    def test_strips_only_named_definitions(self) -> None:
        stripped = strip_unused(DOC, ["unusedone", "unusedtwo", "unusedthree"])
        assert "unusedone" not in stripped
        assert "unusedtwo" not in stripped
        assert "unusedthree" not in stripped
        assert "\\newcommand{\\used}{USED}" in stripped
        assert "\\used{} and \\usedargs[a]{b}" in stripped

    def test_stripped_document_still_parses(self) -> None:
        stripped = strip_unused(DOC, scan_unused(DOC).unused)
        assert find_definitions(stripped)[1] == 0
        assert {d.name for d in find_definitions(stripped)[0]} == {"used", "usedargs"}

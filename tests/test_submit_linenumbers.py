from tex_tool.submit.linenumbers import read_state, strip_linenos


class TestReadState:
    def test_aastex_class_option(self) -> None:
        state = read_state("\\documentclass[linenumbers]{aastex631}\n\\begin{document}\n")
        assert state.aastex
        assert state.class_option
        assert state.active

    def test_aastex_among_other_options(self) -> None:
        state = read_state("\\documentclass[twocolumn,linenumbers]{aastex631}\n")
        assert state.class_option
        assert state.active

    def test_aastex_without_option(self) -> None:
        state = read_state("\\documentclass[twocolumn]{aastex631}\n")
        assert state.aastex
        assert not state.class_option
        assert not state.active

    def test_generic_package_and_command(self) -> None:
        text = "\\documentclass{article}\n\\usepackage{lineno}\n\\linenumbers\n"
        state = read_state(text)
        assert not state.aastex
        assert state.package
        assert state.command
        assert state.active

    def test_package_without_command_is_inactive(self) -> None:
        state = read_state("\\documentclass{article}\n\\usepackage[mathlines]{lineno}\n")
        assert state.package
        assert not state.active

    def test_nothing(self) -> None:
        state = read_state("\\documentclass{article}\nHello.\n")
        assert not state.active
        assert not state.package
        assert not state.class_option
        assert state.document_class == "article"


class TestStripLinenos:
    def test_strips_aastex_option_only(self) -> None:
        text = "\\documentclass[twocolumn,linenumbers]{aastex631}\nbody\n"
        stripped, removals = strip_linenos(text)
        assert stripped == "\\documentclass[twocolumn]{aastex631}\nbody\n"
        assert removals == ["removed 'linenumbers' class option"]
        assert not read_state(stripped).active

    def test_option_only_leaves_bare_documentclass(self) -> None:
        stripped, _ = strip_linenos("\\documentclass[linenumbers]{aastex7}\n")
        assert stripped == "\\documentclass{aastex7}\n"

    def test_strips_package_line_and_command(self) -> None:
        text = (
            "\\documentclass{article}\n"
            "\\usepackage{graphicx}\n"
            "\\usepackage[mathlines]{lineno}\n"
            "\\linenumbers\n"
            "body\n"
        )
        stripped, removals = strip_linenos(text)
        assert "lineno" not in stripped
        assert "\\linenumbers" not in stripped
        assert "\\usepackage{graphicx}" in stripped
        assert "body" in stripped
        assert len(removals) == 2
        assert not read_state(stripped).package

    def test_package_in_a_list_keeps_siblings(self) -> None:
        text = "\\documentclass{article}\n\\usepackage{graphicx,lineno}\nbody\n"
        stripped, removals = strip_linenos(text)
        assert "\\usepackage{graphicx}" in stripped
        assert "lineno" not in stripped
        assert any("\\usepackage list" in r for r in removals)

    def test_command_inline_keeps_the_line(self) -> None:
        stripped, _ = strip_linenos("text \\linenumbers more\n")
        assert stripped == "text  more\n"

    def test_does_not_touch_similar_names(self) -> None:
        text = "\\documentclass{article}\n\\nolinenumbers\n\\linenumbersx\n"
        stripped, _ = strip_linenos(text)
        assert "\\nolinenumbers" in stripped
        assert "\\linenumbersx" in stripped

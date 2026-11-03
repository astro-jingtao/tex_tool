from tex_tool.submit.linenumbers import read_state


class TestReadState:
    def test_aastex_class_option(self) -> None:
        state = read_state("\\documentclass[linenumbers]{aastex701}\n\\begin{document}\n")
        assert state.aastex
        assert state.class_option
        assert state.active

    def test_aastex_among_other_options(self) -> None:
        state = read_state("\\documentclass[twocolumn,linenumbers]{aastex701}\n")
        assert state.class_option
        assert state.active

    def test_aastex_without_option(self) -> None:
        state = read_state("\\documentclass[twocolumn]{aastex701}\n")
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

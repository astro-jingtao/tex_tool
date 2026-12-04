# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project overview

`tex_tool` is a small Python library packaged as `tex_tool` with one console script (`tex-tool`) whose subcommand tree covers TeX, BibTeX, LTeX, and submission-preparation workflows. It uses a `src/` layout and setuptools with `pyproject.toml`; the agent-skill tree ships as package data from `src/tex_tool/skills/` (`[tool.setuptools.package-data]` in `pyproject.toml`). Usage detail lives in @README.md; this file keeps the agent-facing map.

## Commands

```bash
# Editable install
pip install -e .

# Run all tests (uses pytest, tmp_path fixture — no other plugins needed)
pytest

# Run a single test file
pytest tests/test_merge_bib.py

# Run a single test class
pytest tests/test_merge_bib.py::TestMergeBib

# CLI smoke
tex-tool --help
tex-tool bib add --help
tex-tool submit init --list
```

## Architecture

**Package layout (`src/tex_tool/`):**

- `cli.py` — the single CLI entry point: builds the whole subcommand tree (`tex-tool bib ...`, `tex-tool dict ...`, `tex-tool submit ...`, `tex-tool clean`, `tex-tool abstract`) from the feature modules and dispatches. The only place that maps argv → run function.
- `bib/merge_bib.py` — merges multiple `.bib` files, removes duplicates by ID (and optionally by DOI). Core function: `remove_duplicates()` returns a 4-tuple of `(kept_dict, removed_list, same_entry_diff_doi_list, same_doi_groups_list)`; `parse_entries()` parses a BibTeX string into entries (nonstandard types such as `@software` accepted).
- `bib/entry_ops.py` — add / rename / search operations on `.bib` files (logic layer, no network). `add` appends the raw BibTeX text — existing formatting and comments are preserved — and fails hard on duplicate keys (nothing written); `rename` patches only the `@type{key,` header.
- `bib/raw_entries.py` — raw-text entry scanner: yields each `@type{key, ...}` block with its character span (brace- and paren-delimited; `@string`/`@preamble`/`@comment` skipped). The shared layer for surgical edits that must not re-serialize the file.
- `bib/dedupe.py` — in-place removal of entries whose DOI duplicates an earlier entry's (normalized comparison, first occurrence kept); only the removed blocks' text is cut.
- `bib/autokey.py` — batch key normalization to `{FirstAuthorLast}{Year}_{Keywords}` (LaTeX accents folded, collaboration words dropped, PascalCase title keywords, collision extension + year letters); patches only entry heads.
- `bib/scix.py` — request layer for the SciX/ADS export API: `export_bibtex(bibcode, token)` fetches one record. The only module that imports urllib; token comes from `--token` or env `SCIX_TOKEN`.
- `clean/comments.py` — wraps the external `arxiv_latex_cleaner` CLI (must be installed separately). Copies the input `.tex` to a temp directory, runs the cleaner, then optionally collapses 3+ consecutive blank lines to one. The subcommand takes a positional `input` argument (not `-i`).
- `submit/` — the submission-preparation pipeline (`tex-tool submit run`; full behavior reference: `docs/submit.md`, file-selection rule `docs/submit-retention.md`), one module per step: `prepare.py` orchestrates on a temp copy of the project and owns the CLI plus the `SubmitOptions` dataclass that carries every option into `prepare_submission(project_dir, options)` (every field optional: a value given wins over the configuration file, `None` defers to it; the resolved switches form a `RunSettings`; default output `<project>/submit/<timestamp>` with its own `.gitignore`; `.git/`, the configuration file and the output root are never staged; `--keep-pdf` leaves the output's compiled PDF in the deliverable and, under `--no-verify`, builds it once); `config.py` loads and validates the per-project configuration file `tex_tool.toml` — one `[submit]` table holding every setting of the run: `main`, `output`, `compile_method`, `hold`, `ignore`, `target`, and the boolean switches `flatten_figures`, `strip_unused_macros`, `verify`, `keep_pdf` (the schema is the `_CHECKS` table, one checker per key; `parse_array` reads a list flag's value — `--hold '["a", "b"]'` — with the same TOML parser, raising `ArgumentTypeError`); `tomllib` on 3.11+, `tomli` below; unknown keys or tables, wrong types and a `target` outside `arxiv`/`aas` are errors — and ships the configuration templates (`templates/<name>.toml`, package data; currently `aastex.toml`) that `tex-tool submit init` copies into a project as its `tex_tool.toml` without overwriting, with `--list` printing the template directory; `retention.py` decides which project files ship, `(auto-discovered ∪ hold) − ignore`: the flattened main file, the images its figure commands resolve to, the class and package files it names (`.cls` of `\documentclass`, `.sty` of `\usepackage`/`\RequirePackage`; `plan_retention` takes a `read_file` callback and follows shipped class/package files recursively — their classes, packages, and `\input` files), the `<stem>.bbl` beside the main file, plus the `hold` list, minus the `ignore` list (globs or `re:` regexes over project-relative paths; ignore cannot remove the main file or a `\bibliography` document's `.bbl`); `linenumbers.py` detects lineno mechanisms (AASTeX class option, `lineno` package, `\linenumbers`) for the check-only `--target arxiv|aas` policy — active line numbers are an error under `arxiv`, missing ones under `aas`, never auto-edited; `figs.py` resolves figure references with graphicx semantics (`FigureReferences`, shared by retention) and flattens subdirectory figures into the output root (`--flatten-figures`), rewriting only references that name a moved file — `\includegraphics`, `\graphicspath`, and the AASTeX figure macros (`\plotone`/`\plottwo`/`\plotfiddle`/`\fig`/`\leftfig`/`\rightfig`/`\boxedfig`/`\rotatefig`); `macros.py` conservatively detects (and with `--strip-unused-macros` removes) unused `\newcommand`-family and `\def` definitions; `verify.py` resolves the compile method (the `--compile-method` array > `compile_method` in `tex_tool.toml` > VSCode LaTeX Workshop recipe when translatable > `pdflatex` twice) and runs the three-way compile comparison (original project via its existing `<stem>.pdf` vs staged copy vs flattened output) over `pdftotext` word streams. External CLIs: `arxiv_latex_cleaner`, `latexpand`, `pdflatex`, `pdftotext`.
- `abstract/extract.py` — extracts the `\begin{abstract}...\end{abstract}` block from a `.tex` file and converts it to arXiv-compatible plain text (macro expansion, font-command conversion, special-character replacement).
- `ltex/combine_dict.py` — merges two LTeX dictionary files by line-wise set union. Takes two positional arguments for the input files.
- `ltex/new_command_to_setting.py` — parses `\newcommand{...}{...}` lines from a `.tex` file and writes a JSON settings file mapping each command name to `"dummy"` (a placeholder that LTeX requires).
- `skills/` — the agent-skill tree shipped as package data (`SKILL-DEPLOY.md` plus one `<name>/skill/` + `meta.yaml` container per skill); `python -m tex_tool.skills` prints its directory and deployment guide.

**CLI tree** (single console script `tex-tool = "tex_tool.cli:main"` in `pyproject.toml`):

| Command | Module |
|---|---|
| `tex-tool bib merge` | `tex_tool.bib.merge_bib` |
| `tex-tool bib add` (with `--rename`/`--autokey`) / `bib rename` / `bib search` | `tex_tool.bib.entry_ops` |
| `tex-tool bib dedupe` | `tex_tool.bib.dedupe` |
| `tex-tool bib autokey` | `tex_tool.bib.autokey` |
| `tex-tool clean` | `tex_tool.clean.comments` |
| `tex-tool submit run` | `tex_tool.submit.prepare` |
| `tex-tool submit init` | `tex_tool.submit.config` |
| `tex-tool dict merge` | `tex_tool.ltex.combine_dict` |
| `tex-tool dict new-command` | `tex_tool.ltex.new_command_to_setting` |
| `tex-tool abstract` | `tex_tool.abstract.extract` |

**Pattern conventions:**

- Every feature module follows the same structure: core logic functions → `COMMAND`/`COMMAND_HELP` constants → `add_subparser(subparsers)` (registers the subcommand, calls `parser.set_defaults(func=run)`) → `run(args)`. The only dispatch lives in `tex_tool.cli:main(argv)`; tests exercise the CLI via `main(["bib", "merge", ...])` without subprocess.
- Tests live in `tests/` mirroring the package layout — `tests/bib/`, `tests/clean/`, `tests/ltex/`, `tests/abstract/`, `tests/submit/` (plus `test_cli.py`/`test_skills.py` at the root; shared fixtures like `tests/submit/example/` sit beside their consumers) — one file per module (`TestMergeBib`, `TestEntryOps`, `TestComments`, etc.). Tests use `tmp_path` for temp files and `capsys` for stdout/stderr capture — standard pytest fixtures, no custom conftest.
- Default values for CLI arguments are module-level constants (e.g., `DEFAULT_BIB_FOLDER`, `DEFAULT_REMOVE_SAME_DOI`, `SCIX_API_BASE`).
- Per-project configuration lives in `tex_tool.toml` at the project root (one `[submit]` table, one key per flag); `--config FILE` replaces the file and each setting has a CLI flag that replaces its value for one run (switches are registered with `argparse.BooleanOptionalAction`, so each has a `--no-` form). Everything is resolved and parsed in the entry layer (`prepare_submission` via `config.discover_config`/`load_config`) — the step functions receive parsed values (patterns, compile steps), never configuration paths.
- Network boundary: only `bib/scix.py` talks to the network. Tests always mock `export_bibtex` — the suite never hits SciX; the one live test self-skips unless `SCIX_TOKEN` is set. External CLI wrappers (`clean`, `submit`) are faked in tests; `submit`'s live integration test self-skips unless the whole toolchain (`arxiv_latex_cleaner`, `latexpand`, `pdflatex`, `pdftotext`) is on PATH.
- Command sync: every change that adds or alters a CLI command updates, in the same commit, the README section, the shipped skill (`src/tex_tool/skills/tex-tool/skill/SKILL.md` plus its `CHANGELOG.md`, and `meta.yaml` when the external dependencies change), and this file's architecture map and command table.

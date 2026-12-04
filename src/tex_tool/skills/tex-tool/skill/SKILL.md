---
name: tex-tool
description: Use the tex-tool CLI for TeX, BibTeX, and LTeX chores — merge or dedupe .bib files, add BibTeX entries by SciX/ADS bibcode, rename or search entries, normalize all entry keys to a Name-Year-Keywords convention, clean arXiv LaTeX, prepare a flattened submission-ready arXiv/AAS copy with compile verification, extract an arXiv-ready abstract, and manage LTeX dictionaries. Use when a task mentions .bib files, bibcodes, tex-tool commands, arxiv_latex_cleaner, LTeX dictionaries or settings, or preparing LaTeX for arXiv or AAS submission.
---

# tex-tool CLI

## Role

Drive the installed `tex-tool` CLI — the `tex_tool` Python package — for TeX, BibTeX, and LTeX chores. One entry point, `tex-tool <group> <command> ...`: the groups `bib`, `dict`, and `submit` (`run`, `init`), plus the top-level `clean` and `abstract`. Only `bib add --scix` touches the network.

Verify before first use in a session: `tex-tool --help` runs (the package is installed and importable). `tex-tool clean` and `tex-tool submit` additionally need the external `arxiv_latex_cleaner` CLI on PATH; `submit` also needs `latexpand`, and its verification step needs `pdflatex` plus `pdftotext`.

To make this skill available to Claude Code on a machine, run `python -m tex_tool.skills` and follow the printed deployment guide.

# Command Reference

## bib — .bib file management

| Command | Effect |
| --- | --- |
| `tex-tool bib merge [-f FOLDER] [-o OUTPUT] [-r REPORT] [--remove-same-doi]` | Merge every `.bib` in FOLDER (default `files`) into OUTPUT (default `merged.bib`), dedupe by entry key, and write a report to REPORT (default `report.txt`). `--remove-same-doi` additionally drops entries that share a DOI. |
| `tex-tool bib add BIB_FILE (--scix BIBCODE \| --file SOURCE.bib) [--rename NEW_KEY \| --autokey] [--words N] [--token TOKEN] [--api-base URL]` | Append entries to BIB_FILE as raw BibTeX text — existing formatting and comments are preserved; the file is created when missing. `--rename` requires exactly one incoming entry. `--autokey` (mutually exclusive with `--rename`) generates incoming keys as `{FirstAuthorLast}{Year}_{Keywords}` using the `bib autokey` convention, resolving collisions against keys already in BIB_FILE and inside the batch; `--words N` (default 3) sets the keyword length. Entries lacking author, year, or title words keep their incoming key. |
| `tex-tool bib rename BIB_FILE OLD_KEY NEW_KEY` | Patch only the `@type{key,` header; every other byte of the file is untouched. |
| `tex-tool bib dedupe BIB_FILE [--dry-run]` | Remove entries whose DOI duplicates an earlier entry's (case/prefix-normalized), in place, keeping the first of each group; only the removed entries' text blocks are cut, so formatting and comments elsewhere survive byte for byte. `--dry-run` prints the plan without writing. |
| `tex-tool bib autokey BIB_FILE [--words N] [--dry-run]` | Rename every entry key in place to `{FirstAuthorLast}{Year}_{Keywords}`: first author's last name (braces stripped, LaTeX accents ASCII-folded, trailing Collaboration/Team/Group dropped), four-digit year, underscore, then the first N significant title words in PascalCase (default 3; stopwords and roman-numeral series numbers skipped). Collisions extend the keywords, then letter the year (`Smith2020a_...`). Only the `@type{key,` heads are patched; keys already in the convention are untouched, so re-running is a no-op. Entries missing author/year/title words are skipped with a printed reason. |
| `tex-tool bib search QUERY [PATHS...] [--field NAME]` | Case-insensitive substring search; PATHS are `.bib` files or folders (default `./files`). Without `--field`, the entry key, entry type, and all field values are searched; `--field NAME` (title, author, doi, year, ...) restricts to that field, `--field key` to the entry key. Output is `[type] key: title` lines plus a count. |

`add` and `rename` raise before writing anything on a key collision — resolve the duplicate, never force:

- `add`: an incoming key already present in BIB_FILE, or duplicated inside the incoming batch → nothing is written.
- `rename`: OLD_KEY missing, OLD_KEY appearing more than once, NEW_KEY equal to OLD_KEY, or NEW_KEY already present → nothing is written.

## SciX fetch — `bib add --scix`

- Token: `--token` or the environment variable `SCIX_TOKEN` (generate one at https://scixplorer.org/user/settings/token). Never write the token into tracked files, logs, or reports.
- Default API base is `https://scixplorer.org`; when it is unreachable, `--api-base https://api.adsabs.harvard.edu` speaks the same wire API (an ADS token works there).

## clean / abstract — single .tex files

| Command | Effect |
| --- | --- |
| `tex-tool clean INPUT.tex [-o OUTPUT] [--keep-newlines]` | Run `arxiv_latex_cleaner` on a temp copy of INPUT; output defaults to `<stem>_cleaned.tex` beside the input. Blank-line runs of 3 or more collapse to one unless `--keep-newlines` is given. |
| `tex-tool abstract INPUT.tex [-o OUTPUT]` | Extract the `abstract` environment as arXiv-compatible plain text (preamble macro expansion, font-command conversion, special-character replacement). Default prints to stdout. |

## submit — submission-ready project copy

`tex-tool submit run PROJECT_DIR [--config FILE] [-o OUTPUT] [--main FILE] [--target {arxiv,aas}] [--flatten-figures | --no-flatten-figures] [--strip-unused-macros | --no-strip-unused-macros] [--compile-method ARRAY] [--hold ARRAY] [--ignore ARRAY] [--verify | --no-verify] [--keep-pdf | --no-keep-pdf]`

Builds a flattened, submission-ready copy of a whole LaTeX project. Every step runs on a temp copy:

The project's configuration is `tex_tool.toml` at its root — TOML, one `[submit]` table, every key optional: `main` (the root file), `output` (the output directory; a relative path anchors at the project root), `compile_method` (an array of command lines), `hold` and `ignore` (arrays of patterns), `target` (`"arxiv"` or `"aas"`), and the switches `flatten_figures`, `strip_unused_macros`, `verify`, `keep_pdf` (booleans; off, off, on, off by default). A flag given by hand wins for its own setting (`--main`, `-o`, `--target`, `--compile-method ARRAY`, `--hold ARRAY`, `--ignore ARRAY`; the three array flags take their value in the file's own TOML syntax — `--hold '["orcid-ID.png", "*.bst"]'`, `--compile-method '["latexmk -pdf %DOC%"]'`, the whole array quoted for the shell, read by the same parser — and replace the file's value of that kind, never merged with it; a bare file path is a usage error) — a switch in both directions: `--flatten-figures` or `--no-flatten-figures`, `--strip-unused-macros` or `--no-strip-unused-macros`, `--verify` or `--no-verify`, `--keep-pdf` or `--no-keep-pdf` — and `--config FILE` replaces the whole file. The configuration is validated at the start of the run — invalid TOML, a table other than `[submit]`, an unknown key, a wrong type, a `target` outside its two names, a broken compile method are errors naming the file and the key, before anything is written. The file is tool state: never staged, never shipped.

1. `arxiv_latex_cleaner` removes comments from the `.tex` files; which files ship is decided in step 3, not by the cleaner.
2. `latexpand` inlines `\input`/`\include` into the single main `.tex`; leftover `.tex` files and emptied directories are removed.
3. File retention — the deliverable keeps exactly `(auto-discovered ∪ hold) − ignore`. Auto-discovered content: the flattened file; the image files its figure commands resolve to (graphicx semantics — `\includegraphics` and the AASTeX figure macros, every `\graphicspath` directory tried as a prefix); the class and package files it names when the project holds them — the `.cls` of `\documentclass`, the `.sty` of every `\usepackage`/`\RequirePackage` name — and, read in turn, what those files name: classes of `\LoadClass`/`\LoadClassWithOptions`, further packages, the files of their `\input`/`\InputIfFileExists` (a TeX name resolves against the project root, ignoring case); the `<stem>.bbl` beside the main file when it exists. Hold and ignore are the user's lists: the `hold` and `ignore` keys of the project's `tex_tool.toml`, or the arrays `--hold ARRAY`/`--ignore ARRAY` take, written in the same syntax (the flag replaces the file's list of that kind; they are not merged). One pattern per string of the array (`#` strings and blank strings skipped), matched against the project-relative path: a glob must match the whole path (`*` also crosses `/`; a plain file name is a glob without wildcards), `re:` followed by a Python regular expression is searched in the path. Ignore ranks above hold; an ignore pattern matching the main file or the `.bbl` of a `\bibliography` document is an error. An ignored class or package file is not read, so what only it names stays behind with it. The run prints what shipped by which source and what stayed behind. Hold what no text scan can see — the `orcid-ID.png` AASTeX loads conditionally, a `.bst`, a file the main text names with a command outside the figure and package families. A file the document needs but the deliverable lacks surfaces as a verification compile failure; `--no-verify` ships without that proof.
4. The `.bbl` ships next to the flattened file, so the copy compiles without bibtex exactly like the original — for documents using `\bibliography`, a `<stem>.bbl` must already exist next to the main file (compile the project first), otherwise the command refuses to run; documents with an inline or missing bibliography need no `.bbl`.
5. `--flatten-figures` moves subdirectory figures (`.pdf`/`.png`/`.jpg`/`.jpeg`/`.eps`) to the output root and rewrites only the references that name a moved file — `\includegraphics` and the AASTeX figure macros (`\plotone`, `\plottwo`, `\plotfiddle`, `\fig`/`\leftfig`/`\rightfig`/`\boxedfig`/`\rotatefig`) with an explicit path become the bare name (extensionless stays extensionless); bare names resolved via `\graphicspath` stay untouched. Same name or same stem in two directories is an error, not a rename.
6. Line numbers are checked, never edited: `--target arxiv` (default) refuses a document with active line numbers (AASTeX `linenumbers` class option, `lineno` package + `\linenumbers`, or bare `\linenumbers`) — remove them in the source; `--target aas` refuses a document without active line numbers.
7. Unused macro definitions (`\newcommand` family and `\def`) are reported; `--strip-unused-macros` removes them — any occurrence of the name outside its own definition counts as a use, and `\csname` anywhere disables stripping.
8. Unless `--no-verify`: three trees are compared by `pdftotext` word streams — the original project through its existing `<stem>.pdf` (a missing PDF is an error: compile the project first), the staged temp copy, and the flattened output (both compiled by `submit`). Original vs staged copy validates the compile method; staged copy vs output validates the processing. The compile method comes from the `--compile-method ARRAY` flag when given, else `compile_method` in the project's `tex_tool.toml` when set, else the project's `.vscode/settings.json` LaTeX Workshop recipe when translatable, else `pdflatex` twice (one shell-style command per array string; `#` strings and blank strings skipped; placeholders `%DOC%` `%DOCFILE%` `%DIR%` `%OUTDIR%`; problems are errors naming the source and line). Compile artifacts are removed from the deliverable afterwards; `--keep-pdf` leaves `<stem>.pdf` — compiled from the flattened output — in the output directory, and under `--no-verify` compiles the output once for that purpose (`--no-verify` on its own compiles nothing and needs no project PDF).

The root `.tex` is auto-detected (contains `\documentclass`, referenced by no other `.tex`) unless `--main` or the configuration's `main` names it; when several candidates exist the command names them and asks for `--main`. OUTPUT defaults to the configuration's `output`, else `<project>/submit/<timestamp>` inside the project, and carries its own ignore-everything `.gitignore`; previous submit outputs, `.git/` and the `tex_tool.toml` configuration file never enter a submission copy. The final size is printed with a warning above the 50 MB arXiv source limit. The full behavior reference is `docs/submit.md` in the tex_tool repository, the file-selection rule `docs/submit-retention.md`.

## submit init — configuration templates

`tex-tool submit init [PROJECT_DIR] --template NAME` copies a shipped configuration template into the project as its `tex_tool.toml` (default: the current directory); a file already there is left unchanged and reported. `tex-tool submit init --list` prints the template directory (inside the installed package) and the templates; an unknown name is an error listing them. One template ships: `aastex` — a `[submit]` table whose `hold` keeps `orcid-ID.png`, the ORCID icon the AASTeX class loads for authors carrying an ORCID key. Run it before `submit run` on an AASTeX project that has no `tex_tool.toml` yet; the shipped file is a starting point to edit, not a replacement for the project's own configuration.

## dict — LTeX support files

| Command | Effect |
| --- | --- |
| `tex-tool dict merge DICT1 DICT2 [-o OUTPUT]` | Line-wise set union of two LTeX dictionary files; OUTPUT defaults to `dict_combine.txt`. |
| `tex-tool dict new-command [-i INPUT] [-o OUTPUT]` | Parse `\newcommand{...}{...}` lines from INPUT (default `./new_command.tex`) into a JSON settings file mapping each command name to `"dummy"` (OUTPUT defaults to `./setting.json`). |

# Limits

- The skill drives the CLI. Module-level detail — parsing internals, the submit pipeline's exact steps, the abstract pipeline's exact conversion rules — lives in the tex_tool repository's README; consult it before extending the package, not before using the CLI.
- No command edits entry field values: `rename` and `autokey` touch only keys, `add` only appends, `dedupe` only deletes whole duplicate entries.
- `submit` reads and writes `.tex` as UTF-8 with a latin-1 fallback; documents in other encodings need converting first.

# Supporting Files

- `CHANGELOG.md` — this skill's change history; read when updating the skill.

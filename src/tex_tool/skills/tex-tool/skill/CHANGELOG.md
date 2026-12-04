# Changelog — tex-tool

Notable changes, newest first.

## 2026-12-05

### Added

- Every setting of `submit run` is a key of the `[submit]` table in `tex_tool.toml`: `target` (`"arxiv"` or `"aas"`) and the switches `flatten_figures`, `strip_unused_macros`, `verify`, `keep_pdf` (booleans) join `main`, `output`, `compile_method`, `hold` and `ignore`. A flag given by hand replaces the file's value of its own setting for the run, in both directions.

### Changed

- The switches of `submit run` take a `--no-` form that turns off what the configuration file turns on: `--no-flatten-figures`, `--no-strip-unused-macros`, `--no-keep-pdf`, and `--verify` beside the existing `--no-verify`.
- `submit run --hold`, `--ignore` and `--compile-method` take their value as an array written in the configuration file's own syntax — `--hold '["orcid-ID.png", "*.bst"]'`, `--compile-method '["latexmk -pdf %DOC%"]'` — read by the same TOML parser; the whole array is quoted for the shell. Previously each flag named a file with one pattern or command per line; that file form is gone — a list too long for a command line belongs in `tex_tool.toml`, or in another file `--config FILE` names. A value that is not an array of strings (a bare file path, an array the shell split apart) is a usage error of that option.

### Fixed

- `submit run --config FILE`: the project's own `tex_tool.toml` is left out of the staging area and never ships, exactly as when the run reads it; previously a hold list of the replacement file could carry it into the deliverable.

## 2026-12-03

### Added

- `tex-tool submit init [PROJECT_DIR] --template NAME`: copy a shipped configuration template into the project as its `tex_tool.toml`; a file already there is left unchanged and reported. `tex-tool submit init --list` prints the template directory and the templates. One template ships, `aastex`: a `[submit]` table whose `hold` keeps `orcid-ID.png`, the ORCID icon the class loads conditionally.
- `submit run --config FILE`: read the run's configuration from another file instead of the project's `tex_tool.toml`.

### Changed

- `tex-tool submit` is a command group: the pipeline runs as `tex-tool submit run PROJECT_DIR` (previously `tex-tool submit PROJECT_DIR`), and the template command lives under it as `tex-tool submit init` (previously the top-level `tex-tool init`) — starting the configuration is a sub-behavior of `submit`.
- The per-project configuration moves from the `.tex-tool/` directory (`compile-method.txt`, `hold.txt`, `ignore.txt`) into one TOML file, `tex_tool.toml` at the project root, with a single `[submit]` table: `compile_method` (an array of command lines), `hold` and `ignore` (arrays of patterns) — and two settings that had no file before, `main` (the root file) and `output` (the output directory; a relative path anchors at the project root). A flag given by hand still wins for its own setting (`--compile-method`, `--hold`, `--ignore` replace the file's list of that kind; `--main` and `-o` replace `main` and `output`). The configuration is validated at the start of the run — invalid TOML, an unknown key or table, a wrong type, a broken compile method are errors before anything is written, even under `--no-verify`. The configuration file never enters the staging area. The precedence table of every setting is in the repository's `docs/submit.md`.
- `submit` auto-discovery covers what the compile reads: the `.cls` of `\documentclass` and the `.sty` of every `\usepackage`/`\RequirePackage` name ship when the project holds the file, and each shipped class or package file is read in turn — the classes of its `\LoadClass`/`\LoadClassWithOptions`, its further packages, and the files of its `\input`/`\InputIfFileExists` ship as well, recursively. A TeX name resolves against the project root ignoring case; an ignored class or package file is not read, so what only it named stays behind with it. A `.bst` (read by bibtex, not by the compile) stays a hold-list file. The `Files kept` report line names `package` and `input` sources.

## 2026-11-27

### Added

- `submit` file retention: the deliverable keeps exactly `(auto-discovered ∪ hold) − ignore`. Auto-discovered content is the flattened file, the images its figure commands resolve to, the `.cls` named by `\documentclass`, and the `<stem>.bbl` beside the main file. Two user lists add and remove project files unconditionally: `.tex-tool/hold.txt` and `.tex-tool/ignore.txt` inside the project, or the files `--hold FILE`/`--ignore FILE` name. One glob or `re:` regular expression per line, matched against the project-relative path; the run prints what shipped by which source and what stayed behind.
- Per-project configuration directory `.tex-tool/` with fixed file names (`compile-method.txt`, `hold.txt`, `ignore.txt`); a flag naming a file replaces the directory's file of that kind. The compile method now comes from `--compile-method FILE`, else `.tex-tool/compile-method.txt`, else the VSCode recipe, else the default.
- `submit --keep-pdf`: leave `<stem>.pdf`, compiled from the flattened output, in the output directory. Under `--no-verify` the output is compiled once for that purpose.

### Changed

- `submit` no longer ships whatever `arxiv_latex_cleaner` happens to keep. Root files such as a `Makefile` or stray notes used to land in the deliverable; they now stay behind unless held. Root images are no longer restored or exempt automatically — AASTeX's conditionally loaded `orcid-ID.png` ships through the hold list, and the run names it among the files that stayed behind when it is not.
- Figure resolution follows graphicx fully: every `\graphicspath` directory is tried in front of any file argument, and the starred form `\includegraphics*` counts as a figure command.
- `.git/` and `.tex-tool/` are never copied into the staging area.
- Library entry: `prepare_submission(project_dir, options=SubmitOptions())` replaces the keyword-argument list of `prepare_submission`.

## 2026-11-13

### Added
- `submit --compile-method FILE`: pin the verification build with an explicit command list — one shell-style command per line (`#` comments and blank lines skipped), placeholders `%DOC%` `%DOCFILE%` `%DIR%` `%OUTDIR%` supported. Priority: the file over the `.vscode` recipe over the default; file problems are errors, not fallbacks.
- `submit --flatten-figures` also rewrites the AASTeX figure macros (`\plotone`, `\plottwo`, `\plotfiddle`, and the gridline family `\fig`/`\leftfig`/`\rightfig`/`\boxedfig`/`\rotatefig`) when their file argument names a moved figure.
- `submit` prunes subdirectory images that no figure command of the flattened file resolves to (cargo from stale submission copies and figure staging trees — they no longer ship and no longer collide in `--flatten-figures`); root-level files are exempt because classes load files like AASTeX's `orcid-ID.png` conditionally from the working directory.
- `submit` restores root images that `arxiv_latex_cleaner` drops for the same reason: AASTeX loads `orcid-ID.png` from the working directory only for ORCID-carrying authors, and the missing icon visibly changes the typeset author line (caught as a verification word-stream difference on a real paper).

### Changed
- `submit` verification requires the project's own `<stem>.pdf`: the pipeline never compiles the original project anymore (previously it fell back to an incremental in-place compile when no PDF existed). Compile the project first; `--no-verify` needs no PDF.

## 2026-11-03 (2)

### Added
- `submit --flatten-figures`: subdirectory figures move to the output root with `\includegraphics`/`\graphicspath` references rewritten; name/stem collisions are errors.
- Dedicated behavior reference `docs/submit.md` in the tex_tool repository (pipeline, compile-method resolution, three-way verification, error catalogue).

### Changed
- `submit` output defaults to `<project>/submit/<timestamp>` inside the project, carrying its own ignore-everything `.gitignore`; the outside-the-project restriction is gone and previous submit outputs never leak into later runs.
- `submit` verification is three-way (original project vs staged copy vs flattened output); the compile method comes from the project's VSCode LaTeX Workshop settings when translatable, else `pdflatex` twice.
- `submit` line numbers are checked, never edited: `--target arxiv` refuses a document with active line numbers (previously stripped them).
- The `.bbl` prerequisite applies only to documents using `\bibliography`; inline/no-bibliography documents (e.g. the AASTeX v7 sample) proceed without one.

## 2026-11-03

### Added
- `tex-tool submit PROJECT_DIR [-o OUTPUT] [--main FILE] [--target {arxiv,aas}] [--strip-unused-macros] [--no-verify]`: flattened, submission-ready project copy — arxiv_latex_cleaner + latexpand pipeline on a temp copy, .bbl shipped instead of .bib, figures at original resolution, target-specific line-number handling, unused-macro report/strip, and a compile-and-compare verification of the flattened copy against the original.
- `bib add --autokey [--words N]`: generate incoming entry keys with the autokey convention, collision-aware against the target file and the batch.

### Changed
- External CLIs: `submit` additionally needs `latexpand` on PATH (and `pdflatex` + `pdftotext` for its verification step); `arxiv_latex_cleaner` now serves `clean` and `submit`.

## 2026-10-26

### Added
- `tex-tool bib dedupe BIB_FILE [--dry-run]`: in-place same-DOI removal preserving all other bytes.
- `tex-tool bib autokey BIB_FILE [--words N] [--dry-run]`: batch key normalization to `{FirstAuthorLast}{Year}_{Keywords}`.

## 2026-10-22

### Changed
- Single discovery entry `python -m tex_tool.skills`: the skill body, deployment guide, and package metadata all name it as the one way to locate the skills directory.

### Removed
- `tex-tool skills-path` subcommand — the second of two discovery entries for the same directory; the module entry needs no console script.

## 2026-10-22

### Changed
- Skills root moved inside the package: the tree lives at `src/tex_tool/skills/` (installed: `tex_tool/skills/`) instead of the repository root — a checkout-only directory never reaches the consumer.
- `setup.py` build hook removed; the tree ships as package data via MANIFEST.in + include-package-data.
### Added
- Discovery entry `python -m tex_tool.skills`: prints the skills directory and its deployment-guide path.

## 2026-10-22

### Changed
- Skill tree lives at the repository root (`skills/` beside `src/`) and ships inside the package (`tex_tool/skills/`) at build time; the deployment guide deploys from the installed location.
### Added
- `tex-tool skills-path` command printing the packaged skills directory — the deployment entry point named by the guide and the skill body.

## 2026-10-22

### Added
- Initial skill at the package's skills root (`skills/tex-tool/`): full tex-tool command reference — bib merge/add/rename/search, clean, abstract, dict merge/new-command — with defaults, failure semantics, and SciX token discipline.
- `meta.yaml` declaring the `tex-tool` and `arxiv_latex_cleaner` CLI requirements.
- Deployment guide `skills/SKILL-DEPLOY.md`.

### Removed
- Previous copy kept tracked at the repository's `.claude/skills/tex-tool/` — a deployment location, not a source location.

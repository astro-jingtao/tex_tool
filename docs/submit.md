# `tex-tool submit` — behavior reference

`tex-tool submit` is a command group: `tex-tool submit run PROJECT_DIR` builds a flattened, submission-ready copy of a LaTeX project, and `tex-tool submit init` starts a project's configuration from a shipped template. The run produces a single main `.tex` with everything inlined, the `.bbl` shipped next to it, figures at their original resolution, and — unless disabled — a compile-and-compare proof that the processed copy reproduces the original document. The original project is never written to: verification reads its existing `<stem>.pdf`, so the project must be compiled before the run (a normal build also leaves the `.bbl` that `\bibliography` documents must ship).

```text
tex-tool submit run PROJECT_DIR [--config FILE] [-o OUT] [--main FILE] [--target arxiv|aas]
                                [--flatten-figures | --no-flatten-figures]
                                [--strip-unused-macros | --no-strip-unused-macros]
                                [--compile-method ARRAY] [--hold ARRAY] [--ignore ARRAY]
                                [--verify | --no-verify] [--keep-pdf | --no-keep-pdf]
tex-tool submit init [PROJECT_DIR] --template NAME | --list
```

## Output placement

- Default: `<project>/submit/<YYYYMMDD-HHMMSS>` — inside the project, one directory per run.
- The output directory receives its own `.gitignore` containing `*`, so submission copies never show up in `git status`.
- `-o/--output` selects any other directory (inside or outside the project); the only forbidden value is the project directory itself.
- The default `submit/` root and the output path itself are invisible to root-file detection and are never copied into the staging area, so reruns never trip over their own previous outputs. The configuration file `tex_tool.toml` (the project's own or the one `--config` names) and `.git/` are never copied either: tool state is not document content.

## Configuration file

`tex_tool.toml` inside the project carries the command's configuration, so a project keeps its settings without command-line flags. It is TOML; the settings live in one `[submit]` table and every key is optional:

```toml
[submit]
main = "sample7.tex"                                   # the root file; detected when omitted
output = "submit/arxiv"                                # a relative path anchors at the project root
compile_method = ["pdflatex -interaction=nonstopmode %DOC%.tex"]   # one command per string
hold = ["orcid-ID.png"]                                # patterns of project files that ship unconditionally
ignore = ["*.bst"]                                     # patterns of project files that never ship
target = "arxiv"                                       # "arxiv" or "aas": the line-number policy checked
flatten_figures = false                                # move subdirectory figures to the output root
strip_unused_macros = false                            # strip the unused macro definitions the run reports
verify = true                                          # compile-and-compare the deliverable with the project's own build
keep_pdf = false                                       # leave the PDF compiled from the flattened output in the output directory
```

| Key | Type | Replaced by | Content |
| --- | --- | --- | --- |
| `main` | string | `--main FILE` | The root `.tex` file name inside the project |
| `output` | string | `-o`/`--output DIR` | The output directory; a relative path is relative to the project root, where the file lives |
| `compile_method` | array of strings | `--compile-method ARRAY` | The verification build: one command per string, split shell-style |
| `hold` | array of strings | `--hold ARRAY` | Patterns of project files that ship unconditionally |
| `ignore` | array of strings | `--ignore ARRAY` | Patterns of project files that never ship |
| `target` | `"arxiv"` or `"aas"` | `--target` | The line-number policy checked on the flattened file (step 7) |
| `flatten_figures` | boolean | `--flatten-figures` or `--no-flatten-figures` | Move subdirectory figures to the output root (step 6) |
| `strip_unused_macros` | boolean | `--strip-unused-macros` or `--no-strip-unused-macros` | Strip the unused macro definitions the run reports (step 8) |
| `verify` | boolean | `--verify` or `--no-verify` | Compile-and-compare the deliverable with the project's own build ([verification](#verification)) |
| `keep_pdf` | boolean | `--keep-pdf` or `--no-keep-pdf` | Leave the PDF compiled from the flattened output in the output directory |

A flag given by hand replaces the file's value of that setting for the run; the two are never merged. A switch replaces it in both directions — `--verify` turns verification on where the file says `verify = false`, `--no-flatten-figures` turns flattening off where the file says `flatten_figures = true` — so a switch given by hand is never a no-op against the file. The three array settings take their value on the command line in the file's own syntax — `--hold '["orcid-ID.png", "*.bst"]'`, `--compile-method '["latexmk -pdf %DOC%"]'` — read by the same TOML parser, so the rules below for strings apply to them too (a pattern with a backslash goes in a literal string, `'re:^old/\d{4}/'`); an empty array (`--ignore '[]'`) is an empty list. Quote the whole array for the shell — `--hold '["orcid-ID.png", "*.bst"]'` in bash and PowerShell alike; in PowerShell an apostrophe inside the single-quoted array is doubled, so a pattern carrying one goes in a TOML basic string (`'["it''s.png"]'`) and a pattern carrying a backslash in a literal string (`'[''re:^old/\d{4}/'']'`); an array the shell split apart is refused as not an array. A list too long for a command line belongs in `tex_tool.toml`, or in another file named by `--config FILE`. The file itself is replaced by `--config FILE`. The pattern grammar and the retention rule are described in [File retention](submit-retention.md). Problems in the file — invalid TOML, a table other than `[submit]`, an unknown key, a wrong type, a `target` outside its two names — are errors naming the file and the key. A backslash in a basic string (`"..."`) starts an escape sequence: write Windows paths with forward slashes, and a pattern with backslashes — `re:^old/\d{4}/` — in a single-quoted literal string.

### Configuration precedence

Every setting resolves from the most explicit source to the least; a source applies only when the sources above it name nothing. Each one can be given by hand, and a value given by hand always wins over what the run would discover.

| Setting | Given by hand | Configuration file | Discovered | Default |
| --- | --- | --- | --- | --- |
| Configuration file | `--config FILE` | — | `<project>/tex_tool.toml` | none |
| Compile method | `--compile-method ARRAY` | `compile_method` | the `.vscode/settings.json` recipe when it can be translated | `pdflatex` twice |
| Hold list | `--hold ARRAY` | `hold` | — | empty |
| Ignore list | `--ignore ARRAY` | `ignore` | — | empty |
| Root file | `--main FILE` | `main` | the one root `.tex` (step 1) | — (several candidates is an error) |
| Output directory | `-o`/`--output DIR` | `output` | — | `<project>/submit/<timestamp>` |
| Target | `--target` | `target` | — | `arxiv` |
| Figure flattening | `--flatten-figures` / `--no-flatten-figures` | `flatten_figures` | — | off |
| Unused-macro stripping | `--strip-unused-macros` / `--no-strip-unused-macros` | `strip_unused_macros` | — | off |
| Verification | `--verify` / `--no-verify` | `verify` | — | on |
| Kept PDF | `--keep-pdf` / `--no-keep-pdf` | `keep_pdf` | — | off |

A problem in a value given by hand or in the configuration file is an error, never a fallback; the configuration is validated as a whole at the start of the run, before anything is written — a broken compile method is refused even when `--no-verify` skips the compile. Only the `.vscode` recipe, which the run interprets rather than the user writing for it, degrades to the default. The configuration templates are not a precedence layer: `tex-tool submit init` writes a template into the project as its `tex_tool.toml`, from where it is read like any configuration file. The table covers every setting of the run: each flag of `submit run` has its configuration key, and `--config FILE` alone has none — it names the file that holds them.

### Configuration templates

The package ships starting points for the configuration file, one file per document class template, under `templates/` inside the installed `tex_tool/submit` package. `tex-tool submit init --list` prints that directory and the templates it holds:

```text
tex-tool submit init [PROJECT_DIR] --template NAME
tex-tool submit init --list
```

| Template | Content |
| --- | --- |
| `aastex` | A `[submit]` table whose `hold` keeps `orcid-ID.png` — the ORCID icon the AASTeX class loads for authors carrying an ORCID key; no command of the document names it |

`tex-tool submit init` copies the template into the project as `tex_tool.toml` (default: the current directory). A file already there is left unchanged and reported as such — the template is a starting point, never a replacement for the project's own configuration; delete the file to have `init` write it again. The run prints the template directory, where the shipped files can be read. An unknown template name is an error listing the available ones.

## Pipeline

Each step runs on a temp copy; the original tree is read-only to the pipeline.

1. **Root detection.** The root `.tex` is the file at the project root that contains `\documentclass` and is referenced by no other `.tex` (via `\input`/`\include`). Paths under the excluded output directories are invisible. No root → error; several roots → all are named and `--main` is required.
2. **Staging.** The project is copied to a temp directory, skipping the configuration file, `.git/` and the excluded output directories. When the main file uses `\bibliography{...}`, a `<stem>.bbl` must already exist next to it (compile the project first — the submission ships the `.bbl`, not the `.bib`); documents without `\bibliography` (inline or no bibliography) need no `.bbl`. Stale build artifacts of the main file are removed from the copy so every later compile starts fresh.
3. **`arxiv_latex_cleaner`** (external CLI): strips comments from the `.tex` files and writes its own output tree. Which files of that tree ship is not the cleaner's decision — step 5 makes it.
4. **`latexpand`** (TeX Live): inlines `\input`/`\include` into the single main `.tex`; leftover `.tex` files and emptied directories are removed.
5. **File retention.** The deliverable keeps `(auto-discovered ∪ hold) − ignore`. Auto-discovered content is what the document names: the main file itself; the image files its figure commands resolve to under graphicx semantics; the class and package files it names — the `.cls` of `\documentclass`, the `.sty` of every `\usepackage`/`\RequirePackage` — and, read in turn, what those files name (classes of `\LoadClass`, further packages, the files of their `\input`/`\InputIfFileExists`), recursively while the project holds the file; the `<stem>.bbl` beside the main file, when it exists. The hold list adds project files unconditionally, the ignore list removes them unconditionally — except the main file and the `.bbl` a `\bibliography` document needs, which the ignore list cannot remove. Everything else stays behind, and the run lists what stayed behind. Figures keep their original bytes: nothing is downscaled or recompressed. Full reference: [File retention](submit-retention.md).
6. **Figure flattening** (on with `--flatten-figures` or `flatten_figures = true`): every image file (`.pdf`, `.png`, `.jpg`, `.jpeg`, `.eps`) in a subdirectory moves to the output root. References are rewritten **only when they name a moved file** — `\includegraphics` and the AASTeX figure macros (`\plotone`, `\plottwo`, `\plotfiddle`, and the gridline family `\fig`/`\leftfig`/`\rightfig`/`\boxedfig`/`\rotatefig`) with an explicit path become the bare file name, extensionless references stay extensionless, and bare names resolved via `\graphicspath` (e.g. `xx.pdf` while the file lived in `figures/`) stay exactly as they are: after the move they resolve at the root. `\graphicspath` entries lose only the directories the move actually removed; other entries survive. Two different directories may not ship images with the same name or the same stem (graphicx resolves bare names by extension, so a rewrite would silently point both references at one file) — that is an error, not a rename.
7. **Line-number policy** — checked, never edited; the setting is `target` (`--target`, or `target` in the file). `arxiv` (the default) refuses a document with line numbers active (the AASTeX `linenumbers` class option — detected for any `aastex*`/`emulateapj` class — a loaded `lineno` package combined with `\linenumbers`, or the bare `\linenumbers` command); remove them in the source and rerun. A loaded-but-inactive `lineno` package ships as-is with a note. `aas` refuses a document *without* active line numbers.
8. **Unused macros.** Definitions from the `\newcommand` family (including starred variants) and `\def` are reported as unused when the control-sequence name occurs nowhere outside its own definition — occurrences inside other macro definitions count as uses. `\csname` anywhere disables stripping (dynamic names cannot be traced). `--strip-unused-macros` (or `strip_unused_macros = true`) removes the reported definitions from the flattened file.
9. **Final checks.** The flattened file must contain exactly one `\documentclass`. Total output size is printed, with a warning above arXiv's 50 MB source limit. A surviving `.bib` triggers a warning (arXiv builds from the `.bbl`).

## Verification

With verification enabled (the default), the command reads one PDF and compiles two trees, comparing the extracted texts pairwise (`pdftotext` word streams — byte/pixel comparison of separately compiled PDFs is dominated by timestamp and font-embedding noise):

- **the original project** — through its existing `<stem>.pdf`, read-only; a missing PDF is an error asking for a compile first (`submit` never builds the original project — the user's own verified build is the reference);
- **the staged copy** — the faithful temp copy from step 2, compiled from a clean state;
- **the flattened output** — the deliverable itself, compiled from a clean state.

Original vs staged copy validates the *compile method* (a faithful copy that builds differently means the method fails to reproduce the project's own build — or the project's PDF is stale, which the failure message suggests checking). Staged copy vs output validates the *processing*. Each leg prints its own PASS line or fails with word counts and the first differing tokens. After verification the deliverable's build artifacts are removed.

The comparison cannot see a defect the project's own build shares with the deliverable: it assumes the project's own build is the document meant to ship. A bibliography missing from the project is missing from every compared tree and passes — a biblatex document never run through biber has no `<stem>.bbl`, and pdflatex builds it with an empty bibliography and undefined-citation warnings, exit status 0. Step 2 refuses only a `\bibliography` document without its `.bbl`; the `.bbl` of a biblatex document ships when present and is not required.

`--keep-pdf` keeps the one artifact worth looking at: `<stem>.pdf`, compiled from the flattened output, stays in the output directory — also when a leg fails, so the deliverable can be inspected. It is a build artifact, not part of the TeX source. The flag means the same without verification: `--no-verify --keep-pdf` compiles the flattened output once, with the resolved compile method and no comparison, and keeps that PDF; `--no-verify` on its own compiles nothing and needs neither the toolchain nor the project's own PDF. Both settings also live in the configuration file, as `keep_pdf` and `verify`; a flag replaces the file's value for one run.

### Compile method resolution

By descending priority:

1. **A compile method the user wrote** — the array `--compile-method` gives, else `compile_method` in the project's `tex_tool.toml` when the key is set. One command per string (shell-style splitting; blank strings and `#` comments are skipped), the strings together forming the command group that builds the project. The placeholders of the VSCode translation apply (`%DIR%`/`%OUTDIR%` → `.`, `%DOC%`/`%DOCFILE%` → the main stem at run time). Problems — an unsupported placeholder, no commands — are errors naming the source (`--compile-method`, or the configuration file and its key) and the line, raised at the start of the run whatever flags are given; a written compile method never silently falls back.
2. **The project's `.vscode/settings.json`** (LaTeX Workshop configuration) when it can be translated:

- the recipe named by `latex-workshop.latex.recipe.default` when it matches one, otherwise the first recipe;
- each tool's `command` and `args` with `%DIR%`/`%OUTDIR%` resolving to `.` and `%DOC%`/`%DOCFILE%` bound to the main file's stem at run time;
- `//` and `/* */` comments in the JSON are tolerated.

A `.vscode` configuration that cannot be translated — missing, unparseable, tools the recipe names but the config does not define, placeholders outside the supported set — falls back to the default method: `pdflatex` run twice. A chain that includes a driver (`latexmk`) runs once (the driver reruns as needed); an explicit tool chain runs twice so cross-references resolve. Bibliography steps (`bibtex`, `biber`) are skipped on trees that carry no `.bib` — every verification tree ships its `.bbl`.

## Error catalogue

| Condition | Error |
| --- | --- |
| no root `.tex`, or several | names the candidates, asks for `--main` |
| `\bibliography` document without `<stem>.bbl` | refuses to run, asks for a compile first |
| verification on but no `<stem>.pdf` in the project | refuses to run, asks for a compile first |
| figure name or stem collision (flatten) | refuses, names the colliding files |
| `--target arxiv` with active line numbers | refuses, lists the mechanisms to remove |
| `--target aas` without active line numbers | refuses, asks for the `linenumbers` option |
| flattened file with ≠ 1 `\documentclass` | fails the run |
| a compile method the user wrote (the `--compile-method` array, or `compile_method` in `tex_tool.toml`) with no commands or an unsupported placeholder | refuses, naming the source and line |
| a `--hold`, `--ignore` or `--compile-method` value that is not an array of strings — a bare file path, an array the shell split apart | usage error of that option; nothing is written |
| `--config FILE` that does not exist | refuses, naming the file |
| `tex_tool.toml` with invalid TOML, a table other than `[submit]`, an unknown key, a value of the wrong type, or a `target` outside `arxiv`/`aas` | refuses, naming the file and the key; nothing is written |
| a configuration `output` (or `-o`) equal to the project directory | refuses |
| an invalid `re:` pattern in a list — the configuration file's or a flag's array | refuses, naming the list and line |
| an ignore pattern matching the main file or the `.bbl` a `\bibliography` document needs | refuses, naming the pattern and the file; nothing is written |
| compile-method mismatch (original vs staged copy) | fails with differing tokens + stale-PDF hint |
| processing mismatch (staged copy vs output) | fails with differing tokens |
| any compile step nonzero, or no PDF produced | fails with the step's output tail |

External CLI failures (`arxiv_latex_cleaner`, `latexpand`) abort with the tool's stderr.

## External dependencies

| Tool | Used for | Needed |
| --- | --- | --- |
| `arxiv_latex_cleaner` | cleaning pass | always |
| `latexpand` | `\input`/`\include` flattening | always |
| `pdflatex` | default compile method | verification |
| `pdftotext` | PDF text extraction | verification |
| recipe commands (`latexmk`, `xelatex`, ...) | configured compile method | when configured (the `--compile-method` array, `compile_method` in `tex_tool.toml`, or a `.vscode` recipe) |

`.tex` files are read as UTF-8 with a latin-1 fallback. AASTeX v7 documents work against the `aastex701` class, which TeX Live 2022 does not ship: like real AASTeX papers, the live test carries the class file next to the sources (`tests/submit/example/aastex701.cls`, the unmodified LPPL-licensed AASTeX v7.0.1 class — TeX searches the working directory first, so the project's copy is the one used).

## Testing

Tests live in `tests/` mirroring the package layout (`tests/submit/`, `tests/bib/`, ...); the submit modules are covered in `tests/submit/` with the external CLIs faked (`FakeExternals` in `test_prepare.py`, subprocess monkeypatching elsewhere). `test_retention.py` covers the retention decision — the pattern lists, the class and package scan, the plan, its application — and `test_config.py` the configuration file — lookup, parsing, templates and `init`. The three ways a document carries its bibliography — `\bibliography` with a `.bbl`, an inline `thebibliography`, none — each run through the faked pipeline with verification. Live integration tests run the full pipeline with the real toolchain and self-skip when it is missing: one on a small `article` project with figures, a local package chain, a `.bbl` (the `\bibliography` state) and a hold list in `tex_tool.toml`; one on the AASTeX v7 sample skeleton (`tests/submit/example/sample7.tex`: front matter and abstract, no bibliography; class rewritten to `aastex701`, the class file shipped beside it) through the default in-project output, once as is and once with an inline `thebibliography` added.

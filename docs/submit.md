# `tex-tool submit` — behavior reference

`tex-tool submit` builds a flattened, submission-ready copy of a LaTeX project: a single main `.tex` with everything inlined, the `.bbl` shipped next to it, figures at their original resolution, and — unless disabled — a compile-and-compare proof that the processed copy reproduces the original document. The original project is never written to: verification reads its existing `<stem>.pdf`, so the project must be compiled before `submit` runs (a normal build also leaves the `.bbl` that `\bibliography` documents must ship).

```text
tex-tool submit PROJECT_DIR [-o OUT] [--main FILE] [--target arxiv|aas]
                            [--flatten-figures] [--strip-unused-macros]
                            [--compile-method FILE] [--no-verify]
```

## Output placement

- Default: `<project>/submit/<YYYYMMDD-HHMMSS>` — inside the project, one directory per run.
- The output directory receives its own `.gitignore` containing `*`, so submission copies never show up in `git status`.
- `-o/--output` selects any other directory (inside or outside the project); the only forbidden value is the project directory itself.
- The default `submit/` root and the output path itself are invisible to root-file detection and are never copied into the staging area, so reruns never trip over their own previous outputs.

## Pipeline

Each step runs on a temp copy; the original tree is read-only to the pipeline.

1. **Root detection.** The root `.tex` is the file at the project root that contains `\documentclass` and is referenced by no other `.tex` (via `\input`/`\include`). Paths under the excluded output directories are invisible. No root → error; several roots → all are named and `--main` is required.
2. **Staging.** The project is copied to a temp directory, skipping the excluded output directories. When the main file uses `\bibliography{...}`, a `<stem>.bbl` must already exist next to it (compile the project first — the submission ships the `.bbl`, not the `.bib`); documents without `\bibliography` (inline or no bibliography) need no `.bbl`. Stale build artifacts of the main file are removed from the copy so every later compile starts fresh.
3. **`arxiv_latex_cleaner`** (external CLI): strips comments, drops unreferenced files and the `.bib`, copies images at their original resolution — no downsizing or recompression. Root images the cleaner's scan cannot see are restored afterwards: classes load files conditionally from the working directory (AASTeX picks up `orcid-ID.png` only for ORCID-carrying authors — a missing icon visibly changes the typeset author line).
4. **`latexpand`** (TeX Live): inlines `\input`/`\include` into the single main `.tex`; leftover `.tex` files and emptied directories are removed.
5. **Unreferenced-image pruning.** With the single flattened file now the whole document, every subdirectory image that no figure command resolves to is dropped — cargo from stale trees (old submission copies, figure staging directories). Resolution mirrors graphicx: an argument carrying a directory matches only that path; a bare argument matches by name/stem inside a `\graphicspath` directory only. Root-level files are never pruned (classes load files conditionally from the working directory — AASTeX picks up `orcid-ID.png` that way). An over-pruned image would surface as a verification compile failure, never as silent damage.
6. **Figure flattening** (`--flatten-figures`): every image file (`.pdf`, `.png`, `.jpg`, `.jpeg`, `.eps`) in a subdirectory moves to the output root. References are rewritten **only when they name a moved file** — `\includegraphics` and the AASTeX figure macros (`\plotone`, `\plottwo`, `\plotfiddle`, and the gridline family `\fig`/`\leftfig`/`\rightfig`/`\boxedfig`/`\rotatefig`) with an explicit path become the bare file name, extensionless references stay extensionless, and bare names resolved via `\graphicspath` (e.g. `xx.pdf` while the file lived in `figures/`) stay exactly as they are: after the move they resolve at the root. `\graphicspath` entries lose only the directories the move actually removed; other entries survive. Two different directories may not ship images with the same name or the same stem (graphicx resolves bare names by extension, so a rewrite would silently point both references at one file) — that is an error, not a rename.
7. **Line-number policy** — checked, never edited. `--target arxiv` (default) refuses a document with line numbers active (the AASTeX `linenumbers` class option — detected for any `aastex*`/`emulateapj` class — a loaded `lineno` package combined with `\linenumbers`, or the bare `\linenumbers` command); remove them in the source and rerun. A loaded-but-inactive `lineno` package ships as-is with a note. `--target aas` refuses a document *without* active line numbers.
8. **Unused macros.** Definitions from the `\newcommand` family (including starred variants) and `\def` are reported as unused when the control-sequence name occurs nowhere outside its own definition — occurrences inside other macro definitions count as uses. `\csname` anywhere disables stripping (dynamic names cannot be traced). `--strip-unused-macros` removes the reported definitions from the flattened file.
9. **Final checks.** The flattened file must contain exactly one `\documentclass`. Total output size is printed, with a warning above arXiv's 50 MB source limit. A surviving `.bib` triggers a warning (arXiv builds from the `.bbl`).

## Verification

With verification enabled (the default), the command reads one PDF and compiles two trees, comparing the extracted texts pairwise (`pdftotext` word streams — byte/pixel comparison of separately compiled PDFs is dominated by timestamp and font-embedding noise):

- **the original project** — through its existing `<stem>.pdf`, read-only; a missing PDF is an error asking for a compile first (`submit` never builds the original project — the user's own verified build is the reference);
- **the staged copy** — the faithful temp copy from step 2, compiled from a clean state;
- **the flattened output** — the deliverable itself, compiled from a clean state.

Original vs staged copy validates the *compile method* (a faithful copy that builds differently means the method fails to reproduce the project's own build — or the project's PDF is stale, which the failure message suggests checking). Staged copy vs output validates the *processing*. Each leg prints its own PASS line or fails with word counts and the first differing tokens. After verification the deliverable's build artifacts are removed.

### Compile method resolution

By descending priority:

1. **`--compile-method FILE`** — an explicit file, one command per line (shell-style splitting; blank lines and `#` comments are skipped), the lines together forming the command group that builds the project. The placeholders of the VSCode translation apply (`%DIR%`/`%OUTDIR%` → `.`, `%DOC%`/`%DOCFILE%` → the main stem at run time). Problems — a missing file, an unsupported placeholder, a file with no commands — are errors naming the line; an explicit file never silently falls back.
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
| `--compile-method` file missing, empty, or with an unsupported placeholder | refuses, naming the file and line |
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
| recipe commands (`latexmk`, `xelatex`, ...) | configured compile method | when configured (`.vscode` recipe or `--compile-method` file) |

`.tex` files are read as UTF-8 with a latin-1 fallback. AASTeX v7 documents work against the `aastex701` class, which TeX Live 2022 does not ship: like real AASTeX papers, the live test carries the class file next to the sources (`tests/submit/example/aastex701.cls`, the unmodified LPPL-licensed AASTeX v7.0.1 class — TeX searches the working directory first, so the project's copy is the one used).

## Testing

Tests live in `tests/` mirroring the package layout (`tests/submit/`, `tests/bib/`, ...); the submit modules are covered in `tests/submit/` with the external CLIs faked (`FakeExternals` in `test_prepare.py`, subprocess monkeypatching elsewhere). Two live integration tests run the full pipeline with the real toolchain and self-skip when it is missing: one on a small `article` project with figures and a `.bbl`, one on the AASTeX v7 sample (`tests/submit/example/sample7.tex`, class rewritten to `aastex701`, the class file shipped beside it) through the default in-project output.

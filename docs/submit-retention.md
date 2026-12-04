# File retention in `tex-tool submit`

The deliverable of `tex-tool submit` holds exactly the project files that pass one rule:

```text
ships = (auto-discovered OR held) AND NOT ignored
```

A file **ships** when it belongs to the auto-discovered content or matches a pattern of the project's hold list, and matches no pattern of the ignore list. Every other project file stays behind. The original project is only read; the decision runs on the staging copy, after `arxiv_latex_cleaner` and `latexpand`, so it sees the single flattened main file and reads the class and package files it names from the staging copy.

```mermaid
flowchart TD
    file(["A project file, by relative path"]) --> required{"Main file, or the .bbl<br>required by the document?"}
    required -- yes --> keepmain["Ships: required<br>an ignore match is an error"]
    required -- no --> ignored{"Matches an<br>ignore pattern?"}
    ignored -- yes --> out["Stays behind: ignored"]
    ignored -- no --> auto{"Auto-discovered?"}
    auto -- yes --> keepauto["Ships: auto-discovered"]
    auto -- no --> held{"Matches a<br>hold pattern?"}
    held -- yes --> keephold["Ships: held"]
    held -- no --> behind["Stays behind"]
```

## Auto-discovered content

Auto-discovered content is what the document itself names. The rules read the flattened main file, after `latexpand` inlined every `\input`/`\include`.

| Content | Rule | Lands at |
| --- | --- | --- |
| Main file | Always ships. | Output root, under its own name. |
| Figures | Every image file (`.pdf`, `.png`, `.jpg`, `.jpeg`, `.eps`) that a figure command of the flattened file resolves to. The figure commands are `\includegraphics` (starred form included) and the AASTeX figure macros (`\plotone`, `\plottwo`, `\plotfiddle`, `\fig`, `\leftfig`, `\rightfig`, `\boxedfig`, `\rotatefig`). Resolution follows graphicx: each `\graphicspath` directory — the working directory always among them — is tried as a prefix in front of each file argument, and the resulting path must equal the image's path with or without its extension. Matching ignores case. | The image's own relative path; with `--flatten-figures`, the output root. |
| Class and package files | The `.cls` file `\documentclass` names and the `.sty` file of every name `\usepackage`/`\RequirePackage` lists, when the project holds the file. Each file found is read in turn and names more: the classes of `\LoadClass`/`\LoadClassWithOptions`, the packages of its `\usepackage`/`\RequirePackage`/`\RequirePackageWithOptions`, and the files its `\input`/`\InputIfFileExists` read (a name without extension reads `.tex`) — recursively, until nothing new turns up. A TeX name is a path relative to the project root, the compile's working directory, where TeX looks first; it resolves ignoring case. A name the project does not hold is one TeX supplies itself: nothing ships for it. The main file's own `\input`s are not followed — `latexpand` inlined them. | The file's own relative path. |
| Bibliography | The `<stem>.bbl` beside the main file, whenever it exists (arXiv runs no bibtex). A document that uses `\bibliography` must have it — the command refuses to run otherwise. | Output root. |

## The hold and ignore lists

The two lists are the user's part of the rule. The **hold list** keeps files unconditionally; the **ignore list** removes them unconditionally.

| List | Key in `tex_tool.toml` | Flag that replaces the list | Effect |
| --- | --- | --- | --- |
| Hold | `[submit]` `hold` — an array of patterns | `--hold ARRAY` | A matching file ships even when nothing auto-discovers it. |
| Ignore | `[submit]` `ignore` — an array of patterns | `--ignore ARRAY` | A matching file never ships. |

A flag replaces the configuration file's list of that kind for the run; the two are not merged. Without either, the list is empty; an empty array (`--ignore '[]'`) holds no patterns. The flag takes the array in the configuration file's own syntax — `--hold '["orcid-ID.png", "aasjournal.bst"]'`, the whole array quoted for the shell — and the same parser reads it. The pattern grammar is the same in both places: one pattern per string of the array.

### Pattern grammar

One pattern per string of the array. Blank strings and strings that start with `#` are skipped. A pattern is matched against the file's project-relative path with forward slashes — `Makefile`, `figures/fig1.pdf`, `to_submit/2024/main.tex`.

| Form | Written as | Matches when | Examples |
| --- | --- | --- | --- |
| Glob (default) | Anything without the `re:` prefix. A plain file name is a glob without wildcards. | The whole path matches the shell-style pattern. `*` and `?` also match `/`. | `Makefile` — that one file. `*.bst` — every `.bst` file, at any depth. `to_submit/*` — everything under `to_submit/`. |
| Regular expression | `re:` followed by a Python regular expression. | The expression is found anywhere in the path; anchor it with `^` and `$` to match the whole path. | `re:^to_submit/\d{4}/` — the dated submission trees. `re:orcid` — any path containing `orcid`. |

Matching is case-sensitive in both forms. An invalid regular expression is an error naming the list — the flag, or the configuration file and its key — and the line. A pattern carrying backslashes goes in a literal string — `'re:^to_submit/\d{4}/'` — in `tex_tool.toml` and in a flag's array alike, because a basic string would read `\d` as an escape sequence. A pattern that matches no project file changes nothing and is reported with a note, so a mistyped name is visible.

### Precedence and its one limit

Ignore ranks above hold, and both rank above auto-discovery: a file matched by both lists stays behind; an auto-discovered figure named in the ignore list stays behind.

Ignore also cuts the class and package scan: an ignored class or package file is never read, so nothing ships through it. A file that another shipping class or package names as well still ships by that route — ignoring `a.sty` drops `b.sty` when `a.sty` alone required it, and keeps `b.sty` when `c.sty` requires it too.

The limit: the ignore list cannot remove a file the submission is defined by — the main `.tex`, and the `.bbl` of a document that uses `\bibliography`. An ignore pattern that matches one of them is an error naming the pattern and the file; the run stops before anything is written.

### Where held files land

A held file keeps its project-relative path in the deliverable, with one exception: `--flatten-figures` moves every subdirectory image to the output root, a held image included. Only figure commands are rewritten, so a held image that another command names by its directory path loses that reference.

Hold is unconditional in both directions. A pattern that matches a `.tex` file `latexpand` inlined ships the original beside the flattened file — a hold list reading `*` hands the deliverable every project file it can reach.

## The configuration file

`tex_tool.toml` inside the project holds the command's configuration — the root file, the output directory, the compile method and the two lists — in one `[submit]` table, so a project carries its settings without command-line flags. The keys, their types and the precedence of the flags over them are tabulated in [Configuration file](submit.md#configuration-file); `--config FILE` replaces the whole file for a run.

The file belongs to the tool, not to the document. It is never copied into the staging area and never ships, whatever the hold list says. The same holds for version-control metadata (`.git/`) and for the output root (`submit/`, or the directory `-o` or the file's `output` names when it lies inside the project). `tex-tool submit init` writes a shipped template into the project as its `tex_tool.toml`, a starting point that leaves an existing file unchanged — see [Configuration templates](submit.md#configuration-templates).

## What is not a project file

Three kinds of content are outside the rule altogether — neither listed nor holdable:

- **Build artifacts other than PDFs** — auxiliary files, logs, outlines, of any file stem (`.aux`, `.log`, `.out`, `.blg`, `.fls`, `.fdb_latexmk`, `.toc`, `.lof`, `.lot`, `.spl`, `.nav`, `.snm`, `.vrb`).
- **The main file's own build artifacts**, its `<stem>.pdf` included: the project's compiled PDF is the user's build, not document content. The PDF `--keep-pdf` leaves in the output directory is a different file — one `submit` compiled from the flattened deliverable itself ([verification](submit.md#verification)).
- **Tool state** — the configuration file `tex_tool.toml`, `.git/`, the output root.

## What the run reports

The retention step prints what it decided, so nothing stays behind silently:

```text
Files kept: 16 — 13 figure(s), class aastex701.cls, bbl main.bbl, held orcid-ID.png
Not shipped, project root: aasjournal.bst, main.bib, Makefile
Not shipped, other .tex files (inlined when referenced): tables.tex
Not shipped, subdirectories: online_figures/ (20), to_submit/ (108)
Ignored — figures/draft.pdf (re:draft)
Note: hold pattern matches no project file: orcid_id.png
```

`Files kept` counts every shipped file by its source. The `Not shipped` lines name the root files that stay behind, the other `.tex` files (their content is in the flattened file when a command referenced them), and the subdirectory files counted per top-level directory; the lines appear only for groups that are not empty, and one line says so when nothing stayed behind. `Ignored` names each removed file with the pattern that removed it. The full deliverable is listed at the end of the run.

## What auto-discovery cannot see

Auto-discovery reads the flattened main file and the class and package files it names; it does not run TeX. Three kinds of file are invisible to it and ship only through the hold list:

- **Files a class or package loads conditionally.** AASTeX includes `orcid-ID.png` next to the author name when an author carries an ORCID key and the file exists; the class probes the file with `\IfFileExists`, no command of the document names it. Hold it — `tex-tool submit init --template aastex` writes a hold list that does ([Configuration templates](submit.md#configuration-templates)).
- **Files the main text names with commands outside the figure and package families** — `\lstinputlisting`, `\includesvg`, a data file read by a package, a figure passed through a macro argument (`\myfig{plot2}` where `\myfig` calls `\includegraphics`), a `.bst` named by `\bibliographystyle` (bibtex reads it, the compile does not; arXiv runs no bibtex and the `.bbl` already carries the formatted bibliography).
- **Files reached through a macro** — `\InputIfFileExists{\jobname.rty}`, a file name built from parts. Only names written out in full are followed.

With verification on, a file the document needs and the deliverable lacks surfaces as a compile failure of the flattened output. With `--no-verify`, the deliverable ships without that proof.

## A worked example

A paper project in the shape many AASTeX repositories have:

```text
paper/
├── main.tex            \documentclass[twocolumn]{aastex701}, \bibliography{refs},
│                       \graphicspath{{./}{figures/}}, \includegraphics{fig1}, ...
├── main.bbl            produced by the user's bibtex run
├── main.pdf            the user's build
├── aastex701.cls       the class, carried in the project
├── aasjournal.bst      the bibliography style
├── orcid-ID.png        the ORCID icon AASTeX loads for ORCID-carrying authors
├── refs.bib
├── Makefile
├── figures/            fig1.pdf, fig2.pdf
├── online_figures/     extra figures for the online edition, referenced by no figure command
└── to_submit/          2023/, 2024/ — earlier submission copies
```

The author wants the ORCID icon in the deliverable and nothing else beyond the document's own content, so `paper/tex_tool.toml` holds one list:

```toml
[submit]
hold = ["orcid-ID.png"]
```

`tex-tool submit run paper --flatten-figures` then decides:

| File | Ships | By |
| --- | --- | --- |
| `main.tex` | yes, flattened | required |
| `aastex701.cls` | yes | the class `\documentclass` names |
| `main.bbl` | yes | present beside the main file, and required by `\bibliography` |
| `figures/fig1.pdf`, `figures/fig2.pdf` | yes, moved to the root | resolved through `\graphicspath` |
| `orcid-ID.png` | yes | the hold list |
| `main.pdf`, `main.aux` | no | the user's build artifacts |
| `aasjournal.bst`, `refs.bib`, `Makefile` | no | nothing names them |
| `online_figures/`, `to_submit/` | no | no figure command resolves to them |

The run reports `Files kept: 6 — 2 figure(s), class aastex701.cls, bbl main.bbl, held orcid-ID.png` and lists the files that stayed behind. To keep the bibliography style as well, `aasjournal.bst` joins the `hold` array; for one run alone, the flag names both files instead of the file's list: `tex-tool submit run paper --flatten-figures --hold '["orcid-ID.png", "aasjournal.bst"]'`. To leave a file out that auto-discovery would keep, the `ignore` array names it — an ignored file the document does need then fails the verification compile.

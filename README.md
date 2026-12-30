# MCP-Cache · English manuscript

[Reading copy](full.pdf) · [Review copy with line numbers](main.pdf) · [Experiments](https://github.com/zzhaire/mcp-cache/tree/experiment)

This working draft has an English main text and Chinese appendices. Appendix C walks through the price query in Figure 2. The draft is intended for internal review.

## Editing figures

[Editable SVGs](figures/editable/) cover Figures 1, 4–8, 10 and 11. Each file has the same base name as its PDF in [figures](figures/). For a palette change, export the edited SVG to the matching PDF at the original page size. Keep the SVG and PDF together in the commit. The manuscript uses the PDFs directly.

Figures 2, 3, 9 and 12 are available as PDFs in this branch. Figure 8(d) shows the similar-tool test. Check the compiled copy for font substitutions and clipping.

## Build

Use TeX Live or MacTeX with XeLaTeX, latexmk, xeCJK, Fandol and TeX Gyre fonts. Run these commands from the branch root.

```sh
make main
make full
```

The entry point is [main.tex](main.tex). Edit [sections](sections/), [figure and table layouts](exhibits/) and [references.bib](references.bib). The [figure PDFs](figures/) are included. The build does not require model access or experimental data.

[Project overview](https://github.com/zzhaire/mcp-cache/tree/main)

# MCP-Cache · English manuscript

[Reading copy](full.pdf) · [Review copy with line numbers](main.pdf) · [中文版](https://github.com/zzhaire/mcp-cache/tree/paper-zh) · [Experiments](https://github.com/zzhaire/mcp-cache/tree/experiment)

This working draft has an English main text and Chinese appendices. Appendix C walks through the price query in Figure 2. The draft is intended for internal review.

## Build

Use TeX Live or MacTeX with XeLaTeX, latexmk, xeCJK, Fandol and TeX Gyre fonts. Run these commands from the branch root.

```sh
make main
make full
```

The entry point is [main.tex](main.tex). Edit [sections](sections/), [figure and table layouts](exhibits/) and [references.bib](references.bib). The [figure PDFs](figures/) are included. The build does not require model access or experimental data.

[Project overview](https://github.com/zzhaire/mcp-cache/tree/main)

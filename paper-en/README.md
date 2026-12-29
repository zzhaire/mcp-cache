# MCP-Cache manuscript

[Anonymous draft with line numbers](main.pdf) · [Reading copy without line numbers](full.pdf)

Build from the repository root with XeLaTeX, latexmk and a TeX Live installation that includes the TeX Gyre fonts.

```sh
make -C paper-en main
make -C paper-en full
```

Both versions use [main.tex](main.tex), the same [sections](sections/), [exhibits](exhibits/), [figures](figures/) and [bibliography](references.bib). The figures are included as PDFs. Compiling the manuscript requires no experiment data or model access.

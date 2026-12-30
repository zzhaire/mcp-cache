.PHONY: all main full review clean
FLAGS = -xelatex -synctex=1 -interaction=nonstopmode -file-line-error -halt-on-error
all: main
main full review:
	latexmk $(FLAGS) $@.tex
clean:
	latexmk -c main.tex full.tex review.tex

.PHONY: demo dataset gui test clean

PY := python3

demo:
	$(PY) -m accessminer demo

dataset:
	$(PY) -m accessminer generate

gui:
	$(PY) -m accessminer gui

test:
	$(PY) -m unittest discover -s tests -v

clean:
	rm -rf data demo.db reports

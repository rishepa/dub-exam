.PHONY: demo dataset test clean

PY := python3

demo:
	$(PY) -m accessminer demo

dataset:
	$(PY) -m accessminer generate

test:
	$(PY) -m unittest discover -s tests -v

clean:
	rm -rf data demo.db reports

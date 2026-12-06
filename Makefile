.PHONY: demo analyze dataset gui test clean

# На Windows обычно python, на Unix — python3. Переопределяется: make PY=...
ifeq ($(OS),Windows_NT)
PY ?= python
else
PY ?= python3
endif

demo:
	$(PY) -m accessminer demo

analyze:
	$(PY) -m accessminer analyze

dataset:
	$(PY) -m accessminer generate

gui:
	$(PY) -m accessminer gui

test:
	$(PY) -m unittest discover -s tests -v

clean:
	$(PY) -c "import os, shutil; [shutil.rmtree(p, ignore_errors=True) for p in ('data', 'reports')]; os.remove('demo.db') if os.path.exists('demo.db') else None"

.PHONY: install test eval run learn clean dashboard api diagnostics

install:
	pip install -r requirements.txt

test:
	pytest tests/ -v

eval:
	python -m eval.run --split test

learn:
	python main.py learn --adaptive --cycles 3

stats:
	python main.py stats

diagnostics:
	python main.py diagnostics

dashboard:
	python main.py dashboard --port 8080

api:
	python main.py serve-api --port 8000

clean:
	rm -rf __pycache__ .pytest_cache *.db sandbox_workspace/*.py


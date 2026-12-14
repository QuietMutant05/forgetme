.PHONY: install test benchmark web
install:
	pip install -r requirements.txt
test:
	pytest -q
benchmark:       ## downloads WANDS (90 MB) and runs the deletion benchmark, about 10 minutes on a laptop CPU
	python experiments/run_benchmark.py
web:             ## the privacy control center at http://localhost:7860
	uvicorn web.server:app --port 7860

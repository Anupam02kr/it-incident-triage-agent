# Evaluation Guide

## Running the Evaluation Suite
1. Ensure dependencies are installed (`pip install -r requirements.txt`).
2. Run the repeatable evaluation script:
   ```bash
   python -m evaluation.scripts.run_evaluation
   ```
3. Inspect the generated metrics and per-ticket breakdown in `evaluation/results/latest_eval.json`.

## Live Mock Server Mode
To evaluate against a running mock service HTTP server instead of the in-process ASGI transport:
```bash
uvicorn mock_services.app:app --port 8001
python -m evaluation.scripts.run_evaluation --live-mock-api
```

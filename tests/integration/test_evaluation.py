"""Integration test for the repeatable evaluation runner."""

from pathlib import Path

from evaluation.scripts.run_evaluation import run_evaluation


def test_evaluation_runner_generates_real_metrics(project_root: Path, tmp_path: Path):
    dataset = project_root / "evaluation" / "dataset" / "labelled_tickets.json"
    output = tmp_path / "eval_out.json"
    summary = run_evaluation(dataset_path=dataset, output_path=output)

    assert output.exists()
    assert summary["ticket_count"] == 10
    metrics = summary["metrics"]
    assert 0.0 <= metrics["category_accuracy"] <= 1.0
    assert 0.0 <= metrics["severity_accuracy"] <= 1.0
    assert 0.0 <= metrics["retrieval_hit_at_k"] <= 1.0
    assert metrics["report_completeness_rate"] == 1.0

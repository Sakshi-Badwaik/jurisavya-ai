"""Golden-set measurement for extractive mode."""

from evaluation.evaluation_runner import run_evaluation


def test_golden_dataset_meets_targets(local_settings):
    report = run_evaluation(local_settings)
    assert report["failed"] == []
    assert report["retrieval_hit_rate"] >= 0.90
    assert report["answer_correctness"] >= 0.85
    assert report["citation_correctness"] == 1
    assert report["abstention_success"] == 1
    assert report["risk_precision"] == 1
    assert report["risk_recall"] == 1
    assert report["faithfulness"] is None
    assert report["estimated_cost_usd"] is None
    assert report["meets_targets"] is True


def test_evaluation_endpoint_reports_the_same_run(client):
    payload = client.get("/api/evaluation")
    assert payload.status_code == 200
    body = payload.json()
    assert body["meets_targets"] is True
    assert body["cases_passed"] == body["cases_run"]
    assert "secret" not in payload.text

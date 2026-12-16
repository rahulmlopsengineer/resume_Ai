from app.evaluation.metrics import precision_recall_f1, retrieval_metrics
from app.evaluation.runner import run
from app.matching.features import matching_text
from app.matching.skills import skills_in_text


def test_metric_helpers_are_deterministic():
    assert precision_recall_f1(2, 1, 1) == {"precision": 0.666667, "recall": 0.666667, "f1": 0.666667}
    assert retrieval_metrics(["a", "b", "c"], {"a": 3, "c": 1}) == retrieval_metrics(["a", "b", "c"], {"a": 3, "c": 1})


def test_aliases_follow_configured_taxonomy_only():
    assert "javascript" in skills_in_text("Built with JS")
    assert "typescript" in skills_in_text("Used TS")
    assert "postgresql" in skills_in_text("Postgres database")
    assert "node.js" in skills_in_text("Node.js service")
    assert "react" in skills_in_text("React.js client")
    assert "nlp" in skills_in_text("Natural Language Processing (NLP)")
    assert "ci/cd" in skills_in_text("Continuous Integration and Deployment")
    assert "rest_api" in skills_in_text("RESTful API design")
    assert "pytorch" in skills_in_text("PyTorch")
    assert "pytorch" not in skills_in_text("Deep Learning")
    for unsupported in ("ML", "Machine Learning", "deep learning"):
        assert not skills_in_text(unsupported)


def test_sensitive_lines_do_not_change_lexical_features():
    baseline = matching_text("Python and PostgreSQL\nBuilt reporting tools")
    with_sensitive_lines = matching_text("Python and PostgreSQL\nAge: 38\nEmail: synthetic@example.invalid\nBuilt reporting tools")
    assert with_sensitive_lines == baseline


def test_synthetic_evaluation_runs_real_parser_and_matcher():
    report = run()
    assert report["dataset_id"] == "resumeai-synthetic-v2"
    assert report["label_status"] == "provisional_needs_independent_human_review"
    assert report["evidence_integrity"]["invalid_offsets"] == []
    assert report["evidence_integrity"]["valid_offsets"] == report["evidence_integrity"]["expected_skill_spans"]
    assert report["unsupported_term_probe"] == {"Machine Learning": True, "ML": True}
    assert all(report["taxonomy_alias_probe"].values())
    assert report["sensitive_line_invariance"]["unchanged"] is True
    assert "matched" in report["unsupported_requirement_handling"]["job_data"]
    assert report["error_notes"]["page_numbers"].startswith("DOCX parser produces one logical page")
    assert report["retrieval_by_job"]["job_data"]["lexical_tfidf"]["ndcg_at_k"] > 0
    splits = report["split_manifest"]["assignments"]
    assert set(splits) == {"development", "validation", "test"}
    flattened = [resume_id for ids in splits.values() for resume_id in ids]
    assert len(flattened) == len(set(flattened)) == 7
    assert report["split_manifest"]["label_status"] == "provisional_needs_independent_human_review"

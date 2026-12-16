"""Run the checked-in synthetic benchmark through production parsing and matching."""

import argparse
import json
import platform
import tempfile
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

from docx import Document
from reportlab.pdfgen import canvas
from sklearn import __version__ as sklearn_version

from app.evaluation.metrics import precision_recall_f1, retrieval_metrics
from app.ingestion.cleaner import CLEANING_VERSION, clean_text
from app.ingestion.parser import PARSER_VERSION, parse_document
from app.matching.analysis import ResumeMatchInput, analyze_job_resumes
from app.matching.baseline import ALGORITHM_VERSION, VECTOR_CONFIG
from app.matching.features import FEATURE_VERSION, matching_text
from app.matching.skills import SKILL_TAXONOMY, skills_in_text
from app.models.entities import RequirementKind

ROOT = Path(__file__).resolve().parents[2]
DATASET = ROOT / "evaluation" / "datasets" / "v2" / "dataset.json"


def _write_pdf(path: Path, pages: list[str]) -> None:
    pdf = canvas.Canvas(str(path), pagesize=(612, 792))
    for page in pages:
        y = 750
        for line in page.splitlines():
            pdf.drawString(48, y, line[:110])
            y -= 18
            if y < 48:
                break
        pdf.showPage()
    pdf.save()


def _write_docx(path: Path, pages: list[str]) -> None:
    doc = Document()
    for index, page in enumerate(pages):
        for line in page.splitlines():
            if line.strip():
                doc.add_paragraph(line)
        if index < len(pages) - 1:
            doc.add_page_break()
    doc.save(path)


def run(dataset_path: Path = DATASET) -> dict:
    dataset = json.loads(dataset_path.read_text(encoding="utf-8"))
    split_path = dataset_path.with_name("splits.json")
    split_manifest = json.loads(split_path.read_text(encoding="utf-8")) if split_path.exists() else {}
    split_ids = split_manifest.get("splits", {})
    assigned = [resume_id for ids in split_ids.values() for resume_id in ids]
    all_resume_ids = [resume["id"] for resume in dataset["resumes"]]
    if split_ids and (len(assigned) != len(set(assigned)) or set(assigned) != set(all_resume_ids)):
        raise ValueError("Evaluation splits must be disjoint and cover every dataset resume exactly once.")
    corpus: dict[str, dict] = {}
    parser_results: dict[str, dict] = {}
    with tempfile.TemporaryDirectory(prefix="resumeai-eval-") as tmp:
        tmp_path = Path(tmp)
        for resume in dataset["resumes"]:
            per_format = {}
            for fmt in ("pdf", "docx"):
                path = tmp_path / f"{resume['id']}.{fmt}"
                (_write_pdf if fmt == "pdf" else _write_docx)(path, resume["pages"])
                parsed = parse_document(path)
                cleaned = clean_text(parsed.text)
                pages = [
                    {"page_number": p.page_number, "text": clean_text(p.text)}
                    for p in parsed.pages
                ]
                per_format[fmt] = {
                    "cleaned_text": cleaned,
                    "page_data": pages,
                    "status": parsed.status,
                    "warnings": list(parsed.warnings),
                    "page_count": len(parsed.pages),
                    "raw_text": parsed.text,
                }
            corpus[resume["id"]] = per_format
            parser_results[resume["id"]] = per_format

    requirements_by_job = {}
    job_outputs = {}
    split_retrieval = {}
    for job in dataset["jobs"]:
        reqs = [
            type(
                "Requirement",
                (),
                {
                    "id": f"{job['id']}-{i}",
                    "text": r["text"],
                    "kind": RequirementKind(r["kind"]),
                    "importance": r["importance"],
                },
            )()
            for i, r in enumerate(job["requirements"])
        ]
        requirements_by_job[job["id"]] = reqs
        inputs = [
            ResumeMatchInput(
                resume_id=resume["id"],
                application_id=f"synthetic-{resume['id']}",
                extraction_id=f"synthetic-{resume['id']}-pdf",
                cleaned_text=corpus[resume["id"]]["pdf"]["cleaned_text"],
                page_data=corpus[resume["id"]]["pdf"]["page_data"],
                extraction_status="completed",
                extraction_warnings=corpus[resume["id"]]["pdf"]["warnings"],
                parser_version=PARSER_VERSION,
                cleaning_version=CLEANING_VERSION,
            )
            for resume in dataset["resumes"]
        ]
        outputs = analyze_job_resumes(job["description"], reqs, inputs)
        by_id = {row["resume_id"]: row for row in outputs}
        labels = dataset["labels"]["expected_skills"]
        tp = fp = fn = 0
        evidence_checks = {
            "expected_skill_spans": 0,
            "valid_offsets": 0,
            "invalid_offsets": [],
        }
        for resume in dataset["resumes"]:
            rid = resume["id"]
            row = by_id[rid]
            gold, predicted = set(labels[rid]), set(row["skill_evidence"])
            tp += len(gold & predicted)
            fp += len(predicted - gold)
            fn += len(gold - predicted)
            for skill, mentions in row["skill_evidence"].items():
                page_index = {
                    p["page_number"]: p["text"] for p in corpus[rid]["pdf"]["page_data"]
                }
                for mention in mentions:
                    evidence_checks["expected_skill_spans"] += 1
                    page_text = page_index.get(mention["page_number"], "")
                    start, end = mention["start_offset"], mention["end_offset"]
                    if page_text[start:end] == mention["matched_text"]:
                        evidence_checks["valid_offsets"] += 1
                    else:
                        evidence_checks["invalid_offsets"].append(
                            {
                                "resume_id": rid,
                                "skill": skill,
                                "start": start,
                                "end": end,
                            }
                        )
        grades = dataset["labels"]["relevance_grades"][job["id"]]
        lexical = sorted(
            outputs,
            key=lambda item: (
                item["lexical_similarity"]
                if item["lexical_similarity"] is not None
                else -1
            ),
            reverse=True,
        )
        coverage = sorted(
            outputs,
            key=lambda item: (
                item["required_skill_coverage"]
                if item["required_skill_coverage"] is not None
                else -1
            ),
            reverse=True,
        )
        job_outputs[job["id"]] = {
            "lexical_tfidf": {
                "ranking": [r["resume_id"] for r in lexical],
                **retrieval_metrics([r["resume_id"] for r in lexical], grades),
            },
            "required_skill_coverage": {
                "ranking": [r["resume_id"] for r in coverage],
                **retrieval_metrics([r["resume_id"] for r in coverage], grades),
            },
            "outputs": outputs,
        }
        split_retrieval[job["id"]] = {}
        for split_name, split_resume_ids in split_ids.items():
            split_set = set(split_resume_ids)
            split_lexical = [row["resume_id"] for row in lexical if row["resume_id"] in split_set]
            split_coverage = [row["resume_id"] for row in coverage if row["resume_id"] in split_set]
            split_grades = {rid: grades[rid] for rid in split_resume_ids if rid in grades}
            split_retrieval[job["id"]][split_name] = {
                "candidate_count": len(split_lexical),
                "lexical_tfidf": retrieval_metrics(split_lexical, split_grades),
                "required_skill_coverage": retrieval_metrics(split_coverage, split_grades),
            }

    span_tp = span_fp = span_fn = 0
    for resume in dataset["resumes"]:
        rid = resume["id"]
        expected_spans = {
            (
                item["skill"],
                item["page_number"],
                item["start_offset"],
                item["end_offset"],
                item["text"],
            )
            for item in dataset["labels"]["expected_evidence_spans"][rid]
        }
        predicted_spans = {
            (
                skill,
                item["page_number"],
                item["start_offset"],
                item["end_offset"],
                item["matched_text"],
            )
            for skill, mentions in job_outputs[dataset["jobs"][0]["id"]]["outputs"][
                next(
                    i
                    for i, o in enumerate(
                        job_outputs[dataset["jobs"][0]["id"]]["outputs"]
                    )
                    if o["resume_id"] == rid
                )
            ]["skill_evidence"].items()
            for item in mentions
        }
        span_tp += len(expected_spans & predicted_spans)
        span_fp += len(predicted_spans - expected_spans)
        span_fn += len(expected_spans - predicted_spans)
    labels = dataset["labels"]["expected_skills"]
    skill_metrics = precision_recall_f1(tp, fp, fn)
    per_skill_metrics = {}
    for skill in sorted(
        {s for values in labels.values() for s in values}
        | {
            s
            for r in dataset["resumes"]
            for s in SKILL_TAXONOMY
            if s
            in set(job_outputs[next(iter(job_outputs))]["outputs"][0]["skill_evidence"])
        }
    ):
        stp = sum(
            skill in labels[r["id"]]
            and skill
            in next(
                o
                for o in job_outputs[next(iter(job_outputs))]["outputs"]
                if o["resume_id"] == r["id"]
            )["skill_evidence"]
            for r in dataset["resumes"]
        )
        sfp = sum(
            skill not in labels[r["id"]]
            and skill
            in next(
                o
                for o in job_outputs[next(iter(job_outputs))]["outputs"]
                if o["resume_id"] == r["id"]
            )["skill_evidence"]
            for r in dataset["resumes"]
        )
        sfn = sum(
            skill in labels[r["id"]]
            and skill
            not in next(
                o
                for o in job_outputs[next(iter(job_outputs))]["outputs"]
                if o["resume_id"] == r["id"]
            )["skill_evidence"]
            for r in dataset["resumes"]
        )
        per_skill_metrics[skill] = precision_recall_f1(stp, sfp, sfn)

    format_agreement = {}
    for resume in dataset["resumes"]:
        rid = resume["id"]
        format_skills = {}
        format_scores = {}
        for fmt in ("pdf", "docx"):
            data = corpus[rid][fmt]
            reqs = requirements_by_job[dataset["jobs"][0]["id"]]
            single = ResumeMatchInput(
                rid,
                f"synthetic-{rid}",
                f"{rid}-{fmt}",
                data["cleaned_text"],
                data["page_data"],
                "completed",
                data["warnings"],
                PARSER_VERSION,
                CLEANING_VERSION,
            )
            out = analyze_job_resumes(
                dataset["jobs"][0]["description"], reqs, [single]
            )[0]
            format_skills[fmt] = sorted(out["skill_evidence"])
            format_scores[fmt] = out["lexical_similarity"]
        a, b = set(format_skills["pdf"]), set(format_skills["docx"])
        format_agreement[rid] = {
            "skill_jaccard": round(len(a & b) / len(a | b), 6) if a | b else 1.0,
            "pdf_skills": format_skills["pdf"],
            "docx_skills": format_skills["docx"],
            "lexical_score_abs_difference": abs(
                format_scores["pdf"] - format_scores["docx"]
            )
            if format_scores["pdf"] is not None and format_scores["docx"] is not None
            else None,
            "pdf_pages": corpus[rid]["pdf"]["page_count"],
            "docx_logical_pages": corpus[rid]["docx"]["page_count"],
        }

    # Keep unsupported/ambiguous terms distinct from exact reviewed aliases.
    unsupported_probe = {
        term: term.casefold()
        not in {alias for aliases in SKILL_TAXONOMY.values() for alias in aliases}
        for term in ("Machine Learning", "ML")
    }
    taxonomy_alias_probe = {
        term: bool(skills_in_text(term))
        for term in (
            "NLP",
            "Natural Language Processing",
            "CI/CD",
            "Continuous Integration and Deployment",
            "REST API development",
            "RESTful API design",
            "React.js",
        )
    }
    unsupported_handling = {}
    for job in dataset["jobs"]:
        unsupported = dataset["labels"]["unsupported_requirements"].get(job["id"], [])
        counts = Counter()
        for output in job_outputs[job["id"]]["outputs"]:
            for item in (
                output["matched_requirements"] + output["unresolved_requirements"]
            ):
                if item["text"] in unsupported:
                    counts[item["status"]] += 1
        unsupported_handling[job["id"]] = dict(sorted(counts.items()))
    sensitive_probe_text = "Python and PostgreSQL\nAge: 38\nEmail: synthetic@example.invalid\nBuilt reporting tools"
    sensitive_invariance = {
        "baseline_features": matching_text(
            "Python and PostgreSQL\nBuilt reporting tools"
        ),
        "sensitive_lines_added_features": matching_text(sensitive_probe_text),
    }
    sensitive_invariance["unchanged"] = (
        sensitive_invariance["baseline_features"]
        == sensitive_invariance["sensitive_lines_added_features"]
    )
    report = {
        "report_version": "1.0.0",
        "dataset_id": dataset["dataset_id"],
        "dataset_seed": dataset["seed"],
        "label_status": dataset["label_status"],
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "environment": {
            "python": platform.python_version(),
            "scikit_learn": sklearn_version,
            "parser_version": PARSER_VERSION,
            "cleaning_version": CLEANING_VERSION,
            "algorithm_version": ALGORITHM_VERSION,
            "feature_version": FEATURE_VERSION,
            "vectorizer_config": VECTOR_CONFIG,
        },
        "scope": "Synthetic-only offline benchmark; not representative of real applicants and not a hiring-success prediction.",
        "skill_extraction_micro": skill_metrics,
        "skill_extraction_by_skill": per_skill_metrics,
        "evidence_integrity": {
            **evidence_checks,
            "exact_span_match": precision_recall_f1(span_tp, span_fp, span_fn),
            "expected_labeled_spans": sum(
                len(v) for v in dataset["labels"]["expected_evidence_spans"].values()
            ),
        },
        "parser_quality": {
            rid: {
                fmt: {
                    "status": data["status"],
                    "warnings": data["warnings"],
                    "page_count": data["page_count"],
                    "characters": len(data["cleaned_text"]),
                }
                for fmt, data in formats.items()
            }
            for rid, formats in parser_results.items()
        },
        "retrieval_by_job": {
            job_id: {k: v for k, v in result.items() if k != "outputs"}
            for job_id, result in job_outputs.items()
        },
        "split_manifest": {
            "version": split_manifest.get("version"),
            "seed": split_manifest.get("seed"),
            "label_status": dataset["label_status"],
            "assignments": split_ids,
            "retrieval_by_job": split_retrieval,
            "interpretation": "Descriptive slices of one small synthetic benchmark. The baseline has no learned parameters; TF-IDF uses the supplied analysis corpus. These are not independent or real-applicant generalization estimates.",
        },
        "format_consistency": format_agreement,
        "unsupported_term_probe": unsupported_probe,
        "taxonomy_alias_probe": taxonomy_alias_probe,
        "unsupported_requirement_handling": unsupported_handling,
        "sensitive_line_invariance": sensitive_invariance,
        "error_notes": {
            "label_review": "Relevance grades and expected skills are synthetic author annotations and require independent review; no claims are calibrated until reviewed.",
            "page_numbers": "DOCX parser produces one logical page, so native PDF-to-DOCX page-number parity is not measurable.",
            "proficiency": "Mention coverage measures explicit mentions only and does not establish proficiency.",
        },
    }
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", type=Path, default=DATASET)
    parser.add_argument("--output", type=Path, default=Path("evaluation-report.json"))
    args = parser.parse_args()
    report = run(args.dataset)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    print(
        json.dumps(
            {
                "report": str(args.output),
                "dataset": report["dataset_id"],
                "skill_extraction_micro": report["skill_extraction_micro"],
                "evidence_integrity": report["evidence_integrity"],
                "retrieval_by_job": report["retrieval_by_job"],
            },
            indent=2,
        )
    )

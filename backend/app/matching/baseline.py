from dataclasses import dataclass
from typing import Sequence

from sklearn import __version__ as sklearn_version
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity

from app.matching.features import matching_text

ALGORITHM_VERSION = "tfidf-cosine-v2"
VECTOR_CONFIG = {
    "analyzer": "word",
    "lowercase": True,
    "strip_accents": "unicode",
    "ngram_range": [1, 2],
    "sublinear_tf": True,
    "norm": "l2",
    "token_pattern": r"(?u)[A-Za-z0-9][A-Za-z0-9_+#]*(?:\.[A-Za-z0-9_+#]+)*",
}


@dataclass(frozen=True)
class SimilarityResult:
    scores: tuple[float | None, ...]
    warnings: tuple[str, ...]
    sklearn_version: str
    vectorizer_config: dict[str, object]


def tfidf_similarities(job_text: str, resume_texts: Sequence[str]) -> SimilarityResult:
    """Fit one job-specific TF-IDF space across the complete supplied applicant corpus."""
    sanitized_job = matching_text(job_text)
    sanitized_resumes = [matching_text(text) for text in resume_texts]
    if not resume_texts:
        return SimilarityResult((), (), sklearn_version, dict(VECTOR_CONFIG))

    vectorizer = TfidfVectorizer(
        lowercase=True,
        strip_accents="unicode",
        ngram_range=(1, 2),
        sublinear_tf=True,
        norm="l2",
        token_pattern=VECTOR_CONFIG["token_pattern"],
    )
    warnings: list[str] = []
    try:
        matrix = vectorizer.fit_transform([sanitized_job, *sanitized_resumes])
    except ValueError:
        return SimilarityResult(
            tuple(None for _ in sanitized_resumes),
            ("NO_TFIDF_VOCABULARY",),
            sklearn_version,
            dict(VECTOR_CONFIG),
        )

    job_has_terms = matrix.getnnz(axis=1)[0] > 0
    resume_has_terms = matrix.getnnz(axis=1)[1:]
    if not job_has_terms:
        warnings.append("JOB_TEXT_HAS_NO_TFIDF_TERMS")
    similarities = cosine_similarity(matrix[0:1], matrix[1:]).ravel()
    scores: list[float | None] = []
    for index, score in enumerate(similarities):
        if not job_has_terms or resume_has_terms[index] == 0:
            scores.append(None)
        else:
            scores.append(round(float(score), 6))
    if any(score is None for score in scores):
        warnings.append("SIMILARITY_UNAVAILABLE_FOR_EMPTY_TEXT")
    return SimilarityResult(
        tuple(scores), tuple(warnings), sklearn_version, dict(VECTOR_CONFIG)
    )

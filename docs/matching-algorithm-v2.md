# Matching algorithm v2 integration

The existing deterministic matching algorithm remains in use: TF-IDF cosine similarity is reported separately from required and preferred explicit-skill mention coverage. Evidence is drawn from the processed resume/CDM and maintains page and offset references. The job-side input is now a validated immutable `JobMatchingSchema` revision that preserves recruiter wording, kind and importance. The analysis stores job schema ID/revision and Resume CDM revision when available. Input fingerprints, vectorizer settings, algorithm version and skill taxonomy version remain recorded.

There is no composite or overall score. The current engine does not evaluate years of experience, education equivalence, certification, project responsibility or proficiency. Those dimensions stay disabled/not evaluable until implemented and evaluated with evidence-aware rules. A score is never a hiring probability.

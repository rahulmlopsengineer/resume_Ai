# Applicant data lifecycle

## Collected and used

The service stores uploaded PDF/DOCX bytes, original filename metadata, content hash for duplicate detection, parser output and page segments, job requirements, separate lexical/skill mention analysis, recruiter status/notes, and audit/task metadata. Resume text is used for parsing and matching against job requirements. The baseline does not compute a hiring probability or establish proficiency.

## Access and deletion

Current authorization uses one configured bearer-token user and scopes candidate records to jobs owned by that user. This is a single-user local design, not organization-level access control. Resume deletion and the retention sweep remove the private object, extraction text, matching analysis rows, original filename, and hash; task/application/review history remains with the resume marked deleted. Ordinary download and extraction endpoints reject deleted content.

`RESUME_RETENTION_DAYS` defaults to 365; zero disables the sweep. Review notes and audit/task records remain until job/account database deletion policies remove them. Review the configured period for the intended use before deployment.

## Backups

Database and object backups can retain deleted data past online deletion. Define encryption, access, expiry, legal hold, and restore-time deletion reconciliation. Do not claim legal compliance from these controls; obtain an appropriate privacy/legal review for the deployment jurisdiction and use.

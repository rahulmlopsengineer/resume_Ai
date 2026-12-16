"""add structured section evidence counters

Revision ID: 20261210_sections
Revises: 20261210_conversation
Create Date: 2026-12-10
"""
from alembic import op
import sqlalchemy as sa
from datetime import datetime, timezone
from uuid import uuid4

from app.ingestion.structurer import normalize_resume


revision = "20261210_sections"
down_revision = "20261210_conversation"
branch_labels = None
depends_on = None


def upgrade() -> None:
    connection = op.get_bind()
    for column in (
        "work_experience_evidence_count",
        "education_evidence_count",
        "certification_evidence_count",
    ):
        op.add_column("structured_resumes", sa.Column(column, sa.Integer(), nullable=False, server_default="0"))

    metadata = sa.MetaData()
    extractions = sa.Table("resume_extractions", metadata, autoload_with=connection)
    structured = sa.Table("structured_resumes", metadata, autoload_with=connection)
    statement = sa.select(extractions).order_by(extractions.c.resume_id).execution_options(stream_results=True)
    batch = []
    for row in connection.execute(statement).mappings().yield_per(250):
        page_data = row["page_data"] or []
        document = normalize_resume(
            page_data,
            fallback_text=row["cleaned_text"] or row["extracted_text"] or "",
            page_count=len(page_data),
            parser_version=row["parser_version"],
            processing_status=row["extraction_status"],
        )
        batch.append({
            "id": uuid4() if connection.dialect.name != "sqlite" else uuid4().hex,
            "resume_id": row["resume_id"],
            "extraction_id": row["id"],
            "schema_version": document["schema_version"],
            "parser_name": document["extraction_metadata"]["parser"],
            "processing_status": document["extraction_metadata"]["processing_status"],
            "internship_evidence_count": len(document["internships"]),
            "project_evidence_count": len(document["projects"]),
            "work_experience_evidence_count": len(document["work_experience"]),
            "education_evidence_count": len(document["education"]),
            "certification_evidence_count": len(document["certifications"]),
            "structured_data": document,
            "created_at": datetime.now(timezone.utc),
        })
        if len(batch) == 250:
            connection.execute(sa.insert(structured), batch)
            batch.clear()
    if batch:
        connection.execute(sa.insert(structured), batch)


def downgrade() -> None:
    for column in (
        "certification_evidence_count",
        "education_evidence_count",
        "work_experience_evidence_count",
    ):
        op.drop_column("structured_resumes", column)

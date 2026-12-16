"""structured resume snapshots for OCR and conversational filtering

Revision ID: 20261210_conversation
Revises: 20261112_discovery
Create Date: 2026-12-10
"""
from alembic import op
import sqlalchemy as sa


revision = "20261210_conversation"
down_revision = "20261112_discovery"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "structured_resumes",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("resume_id", sa.Uuid(), nullable=False),
        sa.Column("extraction_id", sa.Uuid(), nullable=False),
        sa.Column("schema_version", sa.String(length=32), nullable=False),
        sa.Column("parser_name", sa.String(length=64), nullable=False),
        sa.Column("processing_status", sa.String(length=32), nullable=False),
        sa.Column("internship_evidence_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("project_evidence_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("structured_data", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["extraction_id"], ["resume_extractions.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["resume_id"], ["resumes.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("resume_id"),
    )
    op.create_index(op.f("ix_structured_resumes_resume_id"), "structured_resumes", ["resume_id"], unique=False)
    op.create_index(op.f("ix_structured_resumes_extraction_id"), "structured_resumes", ["extraction_id"], unique=False)


def downgrade() -> None:
    op.drop_index(op.f("ix_structured_resumes_extraction_id"), table_name="structured_resumes")
    op.drop_index(op.f("ix_structured_resumes_resume_id"), table_name="structured_resumes")
    op.drop_table("structured_resumes")

"""versioned job matching schema and analysis revision references

Revision ID: 20261212_job_schema
Revises: 20261211_chat_actions
"""
from alembic import op
import sqlalchemy as sa

revision = "20261212_job_schema"
down_revision = "20261211_chat_actions"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "job_matching_schemas",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("job_id", sa.Uuid(), nullable=False),
        sa.Column("job_revision", sa.Integer(), nullable=False),
        sa.Column("schema_version", sa.String(length=32), nullable=False),
        sa.Column("schema_json", sa.JSON(), nullable=False),
        sa.Column("source_fingerprint", sa.String(length=64), nullable=False),
        sa.Column("model_provider", sa.String(length=32), nullable=False),
        sa.Column("model_name", sa.String(length=120), nullable=True),
        sa.Column("prompt_version", sa.String(length=32), nullable=False),
        sa.Column("validation_status", sa.String(length=24), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["job_id"], ["jobs.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("job_id", "job_revision", name="uq_job_matching_schema_revision"),
    )
    op.create_index("ix_job_matching_schemas_job_id", "job_matching_schemas", ["job_id"])
    op.create_index("ix_job_matching_schemas_source_fingerprint", "job_matching_schemas", ["source_fingerprint"])
    with op.batch_alter_table("match_analyses") as batch:
        batch.add_column(sa.Column("job_schema_id", sa.Uuid(), nullable=True))
        batch.add_column(sa.Column("job_schema_revision", sa.Integer(), nullable=True))
        batch.add_column(sa.Column("resume_cdm_revision", sa.Integer(), nullable=True))
        batch.add_column(sa.Column("job_schema_provider", sa.String(length=32), nullable=True))
        batch.add_column(sa.Column("job_schema_model", sa.String(length=120), nullable=True))
        batch.add_column(sa.Column("job_schema_prompt_version", sa.String(length=32), nullable=True))
        batch.create_foreign_key("fk_match_analyses_job_schema", "job_matching_schemas", ["job_schema_id"], ["id"])


def downgrade() -> None:
    with op.batch_alter_table("match_analyses") as batch:
        batch.drop_constraint("fk_match_analyses_job_schema", type_="foreignkey")
        batch.drop_column("resume_cdm_revision")
        batch.drop_column("job_schema_prompt_version")
        batch.drop_column("job_schema_model")
        batch.drop_column("job_schema_provider")
        batch.drop_column("job_schema_revision")
        batch.drop_column("job_schema_id")
    op.drop_index("ix_job_matching_schemas_source_fingerprint", table_name="job_matching_schemas")
    op.drop_index("ix_job_matching_schemas_job_id", table_name="job_matching_schemas")
    op.drop_table("job_matching_schemas")

"""unified ai provider configs

Revision ID: 20261217_ai_providers
Revises: 20261212_job_schema
Create Date: 2026-12-17
"""

from alembic import op
import sqlalchemy as sa


revision = "20261217_ai_providers"
down_revision = "20261212_job_schema"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "ai_provider_configs",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("provider_id", sa.String(length=32), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("selected_model", sa.String(length=120), nullable=True),
        sa.Column("encrypted_api_key", sa.Text(), nullable=True),
        sa.Column("api_key_hint", sa.String(length=32), nullable=True),
        sa.Column("base_url", sa.String(length=300), nullable=True),
        sa.Column("preferences", sa.JSON(), nullable=False),
        sa.Column("last_tested_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_test_status", sa.String(length=32), nullable=True),
        sa.Column("last_test_error", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("user_id", "provider_id", name="uq_ai_provider_user_provider"),
    )
    op.create_index("ix_ai_provider_configs_user_id", "ai_provider_configs", ["user_id"])
    op.create_index("ix_ai_provider_configs_provider_id", "ai_provider_configs", ["provider_id"])


def downgrade() -> None:
    op.drop_index("ix_ai_provider_configs_provider_id", table_name="ai_provider_configs")
    op.drop_index("ix_ai_provider_configs_user_id", table_name="ai_provider_configs")
    op.drop_table("ai_provider_configs")

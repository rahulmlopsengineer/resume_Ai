"""model catalog state, installation tasks and test history

Revision ID: 20261210_models
Revises: 20261210_sections
Create Date: 2026-12-10
"""
from alembic import op
import sqlalchemy as sa


revision = "20261210_models"
down_revision = "20261210_sections"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "model_install_tasks",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("model_id", sa.String(length=120), nullable=False),
        sa.Column("status", sa.String(length=24), nullable=False),
        sa.Column("progress_percent", sa.Float(), nullable=True),
        sa.Column("downloaded_bytes", sa.Integer(), nullable=True),
        sa.Column("total_bytes", sa.Integer(), nullable=True),
        sa.Column("speed_bytes_per_second", sa.Float(), nullable=True),
        sa.Column("message", sa.String(length=240), nullable=False),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("cancel_requested", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_model_install_tasks_model_id", "model_install_tasks", ["model_id"])
    op.create_index("ix_model_install_tasks_status", "model_install_tasks", ["status"])
    op.create_table(
        "model_feature_settings",
        sa.Column("feature", sa.String(length=64), nullable=False),
        sa.Column("model_id", sa.String(length=120), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.Column("configuration", sa.JSON(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("feature"),
    )
    op.create_table(
        "model_test_runs",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("model_id", sa.String(length=120), nullable=False),
        sa.Column("feature", sa.String(length=64), nullable=False),
        sa.Column("status", sa.String(length=24), nullable=False),
        sa.Column("execution_duration_ms", sa.Integer(), nullable=True),
        sa.Column("output_valid", sa.Boolean(), nullable=True),
        sa.Column("result_summary", sa.JSON(), nullable=False),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("tested_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_model_test_runs_model_id", "model_test_runs", ["model_id"])


def downgrade() -> None:
    op.drop_index("ix_model_test_runs_model_id", table_name="model_test_runs")
    op.drop_table("model_test_runs")
    op.drop_table("model_feature_settings")
    op.drop_index("ix_model_install_tasks_status", table_name="model_install_tasks")
    op.drop_index("ix_model_install_tasks_model_id", table_name="model_install_tasks")
    op.drop_table("model_install_tasks")

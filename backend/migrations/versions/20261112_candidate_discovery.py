"""candidate discovery filters and review marker

Revision ID: 20261112_discovery
Revises: 20261104_phase4
Create Date: 2026-11-12
"""
from alembic import op
import sqlalchemy as sa


revision = "20261112_discovery"
down_revision = "20261104_phase4"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("applications") as batch_op:
        batch_op.add_column(sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True))
        batch_op.add_column(sa.Column("reviewed_by_id", sa.Uuid(), nullable=True))
        batch_op.create_foreign_key(
            "fk_applications_reviewed_by_id_users",
            "users",
            ["reviewed_by_id"],
            ["id"],
        )
    op.add_column("match_analyses", sa.Column("experience_evidence_count", sa.Integer(), nullable=False, server_default="0"))
    op.add_column("match_analyses", sa.Column("evidence_completeness", sa.Float(), nullable=True))


def downgrade() -> None:
    op.drop_column("match_analyses", "evidence_completeness")
    op.drop_column("match_analyses", "experience_evidence_count")
    with op.batch_alter_table("applications") as batch_op:
        batch_op.drop_constraint("fk_applications_reviewed_by_id_users", type_="foreignkey")
        batch_op.drop_column("reviewed_by_id")
        batch_op.drop_column("reviewed_at")

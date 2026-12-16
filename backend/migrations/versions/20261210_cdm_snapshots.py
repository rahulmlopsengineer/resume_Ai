"""Add versioned Common Data Model snapshots."""
from alembic import op
import sqlalchemy as sa

revision = "20261210_cdm"
down_revision = "20261210_models"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "cdm_snapshots",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("entity_type", sa.String(length=24), nullable=False),
        sa.Column("entity_id", sa.String(length=36), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("schema_version", sa.String(length=32), nullable=False),
        sa.Column("source_fingerprint", sa.String(length=64), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("entity_type", "entity_id", "revision", name="uq_cdm_entity_revision"),
    )
    op.create_index("ix_cdm_snapshots_entity_type", "cdm_snapshots", ["entity_type"])
    op.create_index("ix_cdm_snapshots_entity_id", "cdm_snapshots", ["entity_id"])
    op.create_index("ix_cdm_snapshots_source_fingerprint", "cdm_snapshots", ["source_fingerprint"])
    op.create_index("ix_cdm_entity_latest", "cdm_snapshots", ["entity_type", "entity_id", "revision"])


def downgrade() -> None:
    op.drop_index("ix_cdm_entity_latest", table_name="cdm_snapshots")
    op.drop_index("ix_cdm_snapshots_source_fingerprint", table_name="cdm_snapshots")
    op.drop_index("ix_cdm_snapshots_entity_id", table_name="cdm_snapshots")
    op.drop_index("ix_cdm_snapshots_entity_type", table_name="cdm_snapshots")
    op.drop_table("cdm_snapshots")

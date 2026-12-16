"""idempotent recruiter chat job confirmations

Revision ID: 20261211_chat_actions
Revises: 20261211_chat
Create Date: 2026-12-11
"""
from alembic import op
import sqlalchemy as sa


revision = "20261211_chat_actions"
down_revision = "20261211_chat"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "recruiter_chat_actions",
        sa.Column("action_key", sa.String(length=36), nullable=False),
        sa.Column("session_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("job_id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["session_id"], ["recruiter_chat_sessions.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["job_id"], ["jobs.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("action_key"),
    )
    op.create_index("ix_recruiter_chat_actions_session_id", "recruiter_chat_actions", ["session_id"])
    op.create_index("ix_recruiter_chat_actions_user_id", "recruiter_chat_actions", ["user_id"])
    op.create_index("ix_recruiter_chat_actions_job_id", "recruiter_chat_actions", ["job_id"])


def downgrade() -> None:
    op.drop_index("ix_recruiter_chat_actions_job_id", table_name="recruiter_chat_actions")
    op.drop_index("ix_recruiter_chat_actions_user_id", table_name="recruiter_chat_actions")
    op.drop_index("ix_recruiter_chat_actions_session_id", table_name="recruiter_chat_actions")
    op.drop_table("recruiter_chat_actions")

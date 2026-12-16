"""persistent recruiter chat and pending actions

Revision ID: 20261211_chat
Revises: 20261210_cdm
Create Date: 2026-12-11
"""
from alembic import op
import sqlalchemy as sa


revision = "20261211_chat"
down_revision = "20261210_cdm"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "recruiter_chat_sessions",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("title", sa.String(length=160), nullable=False),
        sa.Column("active_job_id", sa.Uuid(), nullable=True),
        sa.Column("pending_action", sa.JSON(), nullable=True),
        sa.Column("pending_action_key", sa.String(length=36), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["active_job_id"], ["jobs.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("pending_action_key"),
    )
    op.create_index("ix_recruiter_chat_sessions_user_id", "recruiter_chat_sessions", ["user_id"])
    op.create_index("ix_recruiter_chat_sessions_updated_at", "recruiter_chat_sessions", ["updated_at"])
    op.create_table(
        "recruiter_chat_messages",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("session_id", sa.Uuid(), nullable=False),
        sa.Column("role", sa.String(length=16), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("metadata", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["session_id"], ["recruiter_chat_sessions.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_recruiter_chat_messages_session_id", "recruiter_chat_messages", ["session_id"])
    op.create_index("ix_recruiter_chat_messages_created_at", "recruiter_chat_messages", ["created_at"])
    op.create_index("ix_recruiter_chat_messages_session_created", "recruiter_chat_messages", ["session_id", "created_at"])


def downgrade() -> None:
    op.drop_index("ix_recruiter_chat_messages_session_created", table_name="recruiter_chat_messages")
    op.drop_index("ix_recruiter_chat_messages_created_at", table_name="recruiter_chat_messages")
    op.drop_index("ix_recruiter_chat_messages_session_id", table_name="recruiter_chat_messages")
    op.drop_table("recruiter_chat_messages")
    op.drop_index("ix_recruiter_chat_sessions_updated_at", table_name="recruiter_chat_sessions")
    op.drop_index("ix_recruiter_chat_sessions_user_id", table_name="recruiter_chat_sessions")
    op.drop_table("recruiter_chat_sessions")

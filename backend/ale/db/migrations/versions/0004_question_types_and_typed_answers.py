"""question types and typed answers"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "items",
        sa.Column(
            "choices", postgresql.JSONB(none_as_null=True, astext_type=sa.Text()), nullable=True
        ),
    )
    op.add_column(
        "items",
        sa.Column(
            "accepted_answers",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default="[]",
            nullable=False,
        ),
    )
    op.add_column("items", sa.Column("explanation", sa.Text(), nullable=True))
    op.add_column("items", sa.Column("document_id", sa.BigInteger(), nullable=True))
    op.add_column("items", sa.Column("source_page", sa.Integer(), nullable=True))
    op.add_column("items", sa.Column("source_quote", sa.Text(), nullable=True))
    op.create_index(op.f("ix_items_document_id"), "items", ["document_id"], unique=False)
    op.create_foreign_key(
        op.f("fk_items_document_id_documents"),
        "items",
        "documents",
        ["document_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.add_column("review_events", sa.Column("typed_answer", sa.Text(), nullable=True))
    op.add_column("review_events", sa.Column("auto_correct", sa.Boolean(), nullable=True))


def downgrade() -> None:
    op.drop_column("review_events", "auto_correct")
    op.drop_column("review_events", "typed_answer")
    op.drop_constraint(op.f("fk_items_document_id_documents"), "items", type_="foreignkey")
    op.drop_index(op.f("ix_items_document_id"), table_name="items")
    op.drop_column("items", "source_quote")
    op.drop_column("items", "source_page")
    op.drop_column("items", "document_id")
    op.drop_column("items", "explanation")
    op.drop_column("items", "accepted_answers")
    op.drop_column("items", "choices")

"""initial schema"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "users",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=False), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_users")),
        sa.UniqueConstraint("name", name=op.f("uq_users_name")),
    )
    op.create_table(
        "decks",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=False), nullable=False),
        sa.Column("user_id", sa.BigInteger(), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("domain", sa.String(length=32), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name=op.f("fk_decks_user_id_users"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_decks")),
        sa.UniqueConstraint("user_id", "name", name=op.f("uq_decks_user_id_name")),
    )
    op.create_table(
        "items",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=False), nullable=False),
        sa.Column("deck_id", sa.BigInteger(), nullable=False),
        sa.Column("question_type", sa.String(length=32), nullable=False),
        sa.Column("prompt", sa.Text(), nullable=False),
        sa.Column("answer", sa.Text(), nullable=False),
        sa.Column("content_hash", sa.String(length=64), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["deck_id"], ["decks.id"], name=op.f("fk_items_deck_id_decks"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_items")),
        sa.UniqueConstraint("deck_id", "content_hash", name=op.f("uq_items_deck_id_content_hash")),
    )
    op.create_table(
        "experiment_assignments",
        sa.Column("item_id", sa.BigInteger(), nullable=False),
        sa.Column("scheduler", sa.String(length=32), nullable=False),
        sa.Column("propensity", sa.Double(), nullable=False),
        sa.Column(
            "assigned_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["item_id"],
            ["items.id"],
            name=op.f("fk_experiment_assignments_item_id_items"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("item_id", name=op.f("pk_experiment_assignments")),
    )
    op.create_table(
        "memory_states",
        sa.Column("item_id", sa.BigInteger(), nullable=False),
        sa.Column("state", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("due_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_reviewed_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["item_id"],
            ["items.id"],
            name=op.f("fk_memory_states_item_id_items"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("item_id", name=op.f("pk_memory_states")),
    )
    op.create_index(op.f("ix_memory_states_due_at"), "memory_states", ["due_at"], unique=False)
    op.create_table(
        "review_events",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=False), nullable=False),
        sa.Column("client_event_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.BigInteger(), nullable=False),
        sa.Column("item_id", sa.BigInteger(), nullable=False),
        sa.Column("shown_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("duration_ms", sa.Integer(), nullable=False),
        sa.Column("grade", sa.Integer(), nullable=False),
        sa.Column("is_correct", sa.Boolean(), nullable=False),
        sa.Column("question_type", sa.String(length=32), nullable=False),
        sa.Column("elapsed_days", sa.Double(), nullable=True),
        sa.Column("predicted_p", sa.Double(), nullable=True),
        sa.Column("scheduler", sa.String(length=32), nullable=False),
        sa.Column("scheduler_version", sa.String(length=64), nullable=False),
        sa.Column("policy", sa.String(length=64), nullable=False),
        sa.Column("policy_version", sa.String(length=64), nullable=False),
        sa.Column("propensity", sa.Double(), nullable=False),
        sa.Column("next_due_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("grade BETWEEN 1 AND 4", name=op.f("ck_review_events_grade_range")),
        sa.CheckConstraint(
            "predicted_p BETWEEN 0 AND 1", name=op.f("ck_review_events_predicted_p_range")
        ),
        sa.CheckConstraint(
            "propensity > 0 AND propensity <= 1", name=op.f("ck_review_events_propensity_range")
        ),
        sa.ForeignKeyConstraint(
            ["item_id"],
            ["items.id"],
            name=op.f("fk_review_events_item_id_items"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_review_events_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_review_events")),
        sa.UniqueConstraint(
            "user_id", "client_event_id", name=op.f("uq_review_events_user_id_client_event_id")
        ),
    )
    op.create_index(op.f("ix_review_events_item_id"), "review_events", ["item_id"], unique=False)
    op.create_index(
        op.f("ix_review_events_user_id_review_events_reviewed_at"),
        "review_events",
        ["user_id", "reviewed_at"],
        unique=False,
    )
    # The review log is append-only: every state and every reported number derives from it.
    # Deletes stay possible, because a user must be able to erase their data.
    op.execute("""
        CREATE FUNCTION forbid_review_event_update() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            RAISE EXCEPTION 'review_events is append-only';
        END $$
    """)
    op.execute("""
        CREATE TRIGGER review_events_append_only BEFORE UPDATE ON review_events
        FOR EACH ROW EXECUTE FUNCTION forbid_review_event_update()
    """)


def downgrade() -> None:
    op.drop_index(
        op.f("ix_review_events_user_id_review_events_reviewed_at"), table_name="review_events"
    )
    op.drop_index(op.f("ix_review_events_item_id"), table_name="review_events")
    op.drop_table("review_events")
    op.execute("DROP FUNCTION forbid_review_event_update")
    op.drop_index(op.f("ix_memory_states_due_at"), table_name="memory_states")
    op.drop_table("memory_states")
    op.drop_table("experiment_assignments")
    op.drop_table("items")
    op.drop_table("decks")
    op.drop_table("users")

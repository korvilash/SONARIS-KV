"""Create persistent Listen users, tokens, and listens."""
from alembic import op
import sqlalchemy as sa

revision = "0001_initial"
down_revision = None
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "users",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("navidrome_server", sa.String(length=2048), nullable=False),
        sa.Column("navidrome_username", sa.String(length=255), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("navidrome_server", "navidrome_username", name="uq_user_navidrome_identity"),
    )
    op.create_table(
        "api_tokens",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("user_id", sa.String(length=36), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("label", sa.String(length=120), nullable=False),
        sa.Column("token_hash", sa.String(length=64), unique=True, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True)),
    )
    op.create_table(
        "listens",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("user_id", sa.String(length=36), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("event_id", sa.String(length=36), nullable=False),
        sa.Column("track_id", sa.String(length=512), nullable=False),
        sa.Column("title", sa.String(length=512), nullable=False),
        sa.Column("artist", sa.String(length=512), nullable=False),
        sa.Column("album", sa.String(length=512), nullable=False),
        sa.Column("artist_id", sa.String(length=512)),
        sa.Column("album_id", sa.String(length=512)),
        sa.Column("version", sa.String(length=512)),
        sa.Column("duration_seconds", sa.Integer(), nullable=False),
        sa.Column("listened_seconds", sa.Integer(), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("scrobbled_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("user_id", "event_id", name="uq_listen_user_event"),
    )
    op.create_index("ix_listens_user_started", "listens", ["user_id", "started_at"])
    op.create_index("ix_listens_user_track", "listens", ["user_id", "track_id"])
    op.create_index("ix_listens_user_artist", "listens", ["user_id", "artist"])
    op.create_index("ix_listens_user_album", "listens", ["user_id", "album", "artist"])


def downgrade():
    op.drop_index("ix_listens_user_album", table_name="listens")
    op.drop_index("ix_listens_user_artist", table_name="listens")
    op.drop_index("ix_listens_user_track", table_name="listens")
    op.drop_index("ix_listens_user_started", table_name="listens")
    op.drop_table("listens")
    op.drop_table("api_tokens")
    op.drop_table("users")

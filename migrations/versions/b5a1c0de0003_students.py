"""student contact and activation fields

Revision ID: b5a1c0de0003
Revises: 093427e0bc44
"""
import sqlalchemy as sa
from alembic import op

revision = "b5a1c0de0003"
down_revision = "093427e0bc44"
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table("students") as b:
        b.add_column(sa.Column("email", sa.String(254)))
        b.add_column(sa.Column("mobile", sa.String(20)))
        b.add_column(sa.Column("activation_hash", sa.String(256)))
        b.add_column(sa.Column("activation_expires", sa.DateTime(timezone=True)))
    with op.batch_alter_table("users") as b:
        b.alter_column("email", existing_type=sa.String(254), nullable=True)


def downgrade():
    op.execute("UPDATE users SET email = username || '@students.invalid' WHERE email IS NULL")
    with op.batch_alter_table("users") as b:
        b.alter_column("email", existing_type=sa.String(254), nullable=False)
    with op.batch_alter_table("students") as b:
        for col in ("activation_expires", "activation_hash", "mobile", "email"):
            b.drop_column(col)

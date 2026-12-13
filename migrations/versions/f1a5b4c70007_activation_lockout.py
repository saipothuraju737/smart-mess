"""count wrong activation codes so guessing can be stopped

Revision ID: f1a5b4c70007
Revises: e9f4a3b60006
"""
import sqlalchemy as sa
from alembic import op

revision = "f1a5b4c70007"
down_revision = "e9f4a3b60006"
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table("students") as b:
        b.add_column(sa.Column("activation_failures", sa.Integer(), nullable=False, server_default="0"))


def downgrade():
    with op.batch_alter_table("students") as b:
        b.drop_column("activation_failures")

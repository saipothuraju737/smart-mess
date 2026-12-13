"""auth fields

Revision ID: 093427e0bc44
Revises: 4ea00f384e41
Create Date: 2026-12-12 00:49:46.606954

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = '093427e0bc44'
down_revision = '4ea00f384e41'
branch_labels = None
depends_on = None


def upgrade():
    # New required columns are added nullable, back-filled for any existing rows, then made required.
    with op.batch_alter_table('institutions', schema=None) as batch_op:
        batch_op.add_column(sa.Column('official_name', sa.String(length=200), nullable=True))
    op.execute("UPDATE institutions SET official_name = name")
    with op.batch_alter_table('institutions', schema=None) as batch_op:
        batch_op.alter_column('official_name', nullable=False)

    with op.batch_alter_table('users', schema=None) as batch_op:
        batch_op.add_column(sa.Column('full_name', sa.String(length=120), nullable=True))
    op.execute("UPDATE users SET full_name = username")
    with op.batch_alter_table('users', schema=None) as batch_op:
        batch_op.alter_column('full_name', nullable=False)

    with op.batch_alter_table('audit_logs', schema=None) as batch_op:
        batch_op.add_column(sa.Column('admin_id', sa.Integer(), nullable=True))
        batch_op.alter_column('user_id', existing_type=sa.INTEGER(), nullable=True)
        batch_op.create_foreign_key(batch_op.f('fk_audit_logs_admin_id'), 'users', ['admin_id'], ['id'])
        batch_op.create_check_constraint('ck_audit_logs_actor', 'num_nonnulls(user_id, admin_id) = 1')


def downgrade():
    with op.batch_alter_table('audit_logs', schema=None) as batch_op:
        batch_op.drop_constraint('ck_audit_logs_actor', type_='check')
        batch_op.drop_constraint(batch_op.f('fk_audit_logs_admin_id'), type_='foreignkey')
        batch_op.drop_column('admin_id')
    op.execute("DELETE FROM audit_logs WHERE user_id IS NULL")
    with op.batch_alter_table('audit_logs', schema=None) as batch_op:
        batch_op.alter_column('user_id', existing_type=sa.INTEGER(), nullable=False)
    with op.batch_alter_table('users', schema=None) as batch_op:
        batch_op.drop_column('full_name')
    with op.batch_alter_table('institutions', schema=None) as batch_op:
        batch_op.drop_column('official_name')

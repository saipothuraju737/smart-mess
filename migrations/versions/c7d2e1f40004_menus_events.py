"""menu description and demand, event meal and impact

Revision ID: c7d2e1f40004
Revises: b5a1c0de0003
"""
import sqlalchemy as sa
from alembic import op

revision = "c7d2e1f40004"
down_revision = "b5a1c0de0003"
branch_labels = None
depends_on = None
TYPES = "'exam_internal','exam_semester','festival','holiday','college_event','special_food','other'"


def upgrade():
    with op.batch_alter_table("menus") as b:
        b.add_column(sa.Column("description", sa.Text()))
        b.add_column(sa.Column("demand_category", sa.String(10), nullable=False, server_default="normal"))
        b.create_check_constraint("ck_menus_demand", "demand_category in ('low','normal','high')")
        b.create_check_constraint("ck_menus_special", "special_level between 0 and 3")
        b.create_check_constraint("ck_menus_diet", "veg or nonveg")
    op.execute(f"UPDATE events SET type = 'other' WHERE type NOT IN ({TYPES})")
    with op.batch_alter_table("events") as b:
        b.add_column(sa.Column("meal_type", sa.String(10)))
        b.add_column(sa.Column("impact", sa.String(10), nullable=False, server_default="unknown"))
        b.create_check_constraint("ck_events_meal", "meal_type is null or meal_type in ('breakfast','lunch','dinner')")
        b.create_check_constraint("ck_events_impact", "impact in ('reduced','increased','none','unknown')")
        b.create_check_constraint("ck_events_type", f"type in ({TYPES})")


def downgrade():
    with op.batch_alter_table("events") as b:
        for name in ("ck_events_type", "ck_events_impact", "ck_events_meal"):
            b.drop_constraint(name, type_="check")
        b.drop_column("impact")
        b.drop_column("meal_type")
    with op.batch_alter_table("menus") as b:
        for name in ("ck_menus_diet", "ck_menus_special", "ck_menus_demand"):
            b.drop_constraint(name, type_="check")
        b.drop_column("demand_category")
        b.drop_column("description")

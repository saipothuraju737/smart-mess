"""waste records: optional kilograms, veg and non-veg waste, waste cannot exceed cooked

Revision ID: e9f4a3b60006
Revises: d8e3f2a50005
"""
import sqlalchemy as sa
from alembic import op

revision = "e9f4a3b60006"
down_revision = "d8e3f2a50005"
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table("meal_records") as b:
        b.alter_column("waste_kg", existing_type=sa.Float(), nullable=True)   # never invent a weight that was not measured
        b.add_column(sa.Column("veg_waste_plates", sa.Integer()))
        b.add_column(sa.Column("nonveg_waste_plates", sa.Integer()))
        b.create_check_constraint(op.f("ck_meal_records_waste"), "waste_plates <= cooked")
        b.create_check_constraint(op.f("ck_meal_records_split"),
            "coalesce(veg_waste_plates, 0) >= 0 and coalesce(nonveg_waste_plates, 0) >= 0 and "
            "coalesce(veg_waste_plates, 0) + coalesce(nonveg_waste_plates, 0) <= waste_plates")


def downgrade():
    with op.batch_alter_table("meal_records") as b:
        b.drop_constraint(op.f("ck_meal_records_split"), type_="check")
        b.drop_constraint(op.f("ck_meal_records_waste"), type_="check")
        b.drop_column("nonveg_waste_plates")
        b.drop_column("veg_waste_plates")
    op.execute("UPDATE meal_records SET waste_kg = 0 WHERE waste_kg IS NULL")
    with op.batch_alter_table("meal_records") as b:
        b.alter_column("waste_kg", existing_type=sa.Float(), nullable=False)

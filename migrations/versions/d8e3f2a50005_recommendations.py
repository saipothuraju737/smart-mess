"""saved recommendations: veg/non-veg split, level, one per meal

Revision ID: d8e3f2a50005
Revises: c7d2e1f40004
"""
import sqlalchemy as sa
from alembic import op

revision = "d8e3f2a50005"
down_revision = "c7d2e1f40004"
branch_labels = None
depends_on = None


# Earlier hand-written migrations accidentally created these with a doubled prefix (for example
# ck_menus_ck_menus_demand). Rename them to the names the models expect; the downgrade puts them back.
DOUBLED = [("audit_logs", "actor"), ("events", "impact"), ("events", "meal"), ("events", "type"),
           ("menus", "demand"), ("menus", "diet"), ("menus", "special")]


def rename(table, old, new):
    op.execute(f"""DO $$ BEGIN
        IF EXISTS (SELECT 1 FROM pg_constraint WHERE conname = '{old}' AND conrelid = '{table}'::regclass) THEN
            ALTER TABLE {table} RENAME CONSTRAINT {old} TO {new};
        END IF; END $$;""")


def upgrade():
    for table, name in DOUBLED:
        rename(table, f"ck_{table}_ck_{table}_{name}", f"ck_{table}_{name}")
    # Keep only the newest row if a meal somehow has several, so the unique rule can be added safely.
    op.execute("""DELETE FROM predictions p USING predictions q WHERE p.institution_id = q.institution_id
                  AND p.meal_date = q.meal_date AND p.meal_type = q.meal_type AND p.id < q.id""")
    with op.batch_alter_table("predictions") as b:
        b.add_column(sa.Column("veg_recommended", sa.Integer(), nullable=False, server_default="0"))
        b.add_column(sa.Column("nonveg_recommended", sa.Integer(), nullable=False, server_default="0"))
        b.add_column(sa.Column("level", sa.String(14), nullable=False, server_default="model"))
        b.add_column(sa.Column("own_numbers", sa.Boolean(), nullable=False, server_default=sa.false()))
        b.drop_constraint(op.f("ck_predictions_positive"), type_="check")
        b.create_check_constraint(op.f("ck_predictions_positive"),
            "veg >= 0 and nonveg >= 0 and recommended >= 0 and veg_recommended >= 0 and nonveg_recommended >= 0")
        b.create_check_constraint(op.f("ck_predictions_level"), "level in ('insufficient','preliminary','model')")
        b.create_unique_constraint(op.f("uq_predictions_institution_id_meal_date_meal_type"), ["institution_id", "meal_date", "meal_type"])


def downgrade():
    with op.batch_alter_table("predictions") as b:
        b.drop_constraint(op.f("uq_predictions_institution_id_meal_date_meal_type"), type_="unique")
        b.drop_constraint(op.f("ck_predictions_level"), type_="check")
        b.drop_constraint(op.f("ck_predictions_positive"), type_="check")
        b.create_check_constraint(op.f("ck_predictions_positive"), "veg >= 0 and nonveg >= 0 and recommended >= 0")
        for col in ("own_numbers", "level", "nonveg_recommended", "veg_recommended"):
            b.drop_column(col)
    for table, name in DOUBLED:
        rename(table, f"ck_{table}_{name}", f"ck_{table}_ck_{table}_{name}")

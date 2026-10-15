"""p04_scenarios"""

import sqlalchemy as sa
from alembic import op

revision = "94d875ec2c14"
down_revision = "27246522f33f"
branch_labels = None
depends_on = None


def upgrade():
    for table, references in (
        (
            "baselines",
            [
                ("model_version_id", "model_versions"),
                ("estimate_id", "estimate_versions"),
                ("schedule_run_id", "schedule_runs"),
            ],
        ),
        ("scenario_runs", [("baseline_id", "baselines")]),
    ):
        op.create_table(
            table,
            sa.Column("id", sa.Uuid(), nullable=False),
            sa.Column(
                "created_at",
                sa.DateTime(timezone=True),
                server_default=sa.text("now()"),
                nullable=False,
            ),
            sa.Column("project_id", sa.Uuid(), nullable=False),
            sa.Column("ordinal", sa.Integer(), nullable=False),
            sa.Column("name", sa.String(200), nullable=False),
            *[sa.Column(column, sa.Uuid(), nullable=False) for column, _ in references],
            sa.Column("engine_version", sa.String(80), nullable=False),
            sa.Column("content_hash", sa.String(64), nullable=False),
            sa.Column("result", sa.JSON(), nullable=False),
            sa.PrimaryKeyConstraint("id", name=op.f(f"pk_{table}")),
            sa.UniqueConstraint("project_id", "ordinal", name=op.f(f"uq_{table}_project_id")),
            sa.CheckConstraint("ordinal > 0", name=op.f(f"ck_{table}_ordinal")),
            sa.ForeignKeyConstraint(
                ["project_id"],
                ["projects.id"],
                name=op.f(f"fk_{table}_project_id_projects"),
                ondelete="CASCADE",
            ),
            *[
                sa.ForeignKeyConstraint(
                    [column],
                    [f"{target}.id"],
                    name=op.f(f"fk_{table}_{column}_{target}"),
                    ondelete="CASCADE",
                )
                for column, target in references
            ],
        )
        op.create_index(op.f(f"ix_{table}_project_id"), table, ["project_id"], unique=False)
    op.execute("""
        CREATE FUNCTION protect_scenario_version() RETURNS trigger LANGUAGE plpgsql AS $$
        DECLARE selected_snapshot uuid;
        BEGIN
            IF TG_OP = 'UPDATE' THEN
                RAISE EXCEPTION 'immutable baseline/scenario version' USING ERRCODE = '23514';
            END IF;
            IF TG_OP = 'DELETE' THEN
                IF EXISTS (SELECT 1 FROM projects WHERE id = OLD.project_id) THEN
                    RAISE EXCEPTION 'individual baseline/scenario deletion forbidden' USING ERRCODE = '23514';
                END IF;
                RETURN OLD;
            END IF;
            IF TG_TABLE_NAME = 'baselines' THEN
                SELECT s.id INTO selected_snapshot FROM design_snapshots s JOIN model_versions v ON v.id = s.model_version_id
                    WHERE v.id = NEW.model_version_id AND v.project_id = NEW.project_id;
                IF selected_snapshot IS NULL
                   OR NOT EXISTS (SELECT 1 FROM estimate_versions WHERE id = NEW.estimate_id AND project_id = NEW.project_id AND snapshot_id = selected_snapshot)
                   OR NOT EXISTS (SELECT 1 FROM schedule_runs WHERE id = NEW.schedule_run_id AND project_id = NEW.project_id AND (snapshot_id IS NULL OR snapshot_id = selected_snapshot)) THEN
                    RAISE EXCEPTION 'baseline references must be coherent within project' USING ERRCODE = '23514';
                END IF;
            ELSE
                IF NOT EXISTS (SELECT 1 FROM baselines WHERE id = NEW.baseline_id AND project_id = NEW.project_id) THEN
                    RAISE EXCEPTION 'scenario baseline must belong to project' USING ERRCODE = '23514';
                END IF;
            END IF;
            RETURN NEW;
        END $$;
    """)
    for table in ("baselines", "scenario_runs"):
        op.execute(
            f"CREATE TRIGGER immutable_{table} BEFORE INSERT OR UPDATE OR DELETE ON {table} FOR EACH ROW EXECUTE FUNCTION protect_scenario_version()"
        )


def downgrade():
    for table in ("scenario_runs", "baselines"):
        op.drop_index(op.f(f"ix_{table}_project_id"), table_name=table)
        op.drop_table(table)
    op.execute("DROP FUNCTION protect_scenario_version()")

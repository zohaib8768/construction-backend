"""p05_ifc_import"""

import sqlalchemy as sa
from alembic import op

revision = "617d83b253a9"
down_revision = "94d875ec2c14"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("model_versions", sa.Column("asset_id", sa.Uuid(), nullable=True))
    op.create_foreign_key(
        op.f("fk_model_versions_asset_id_assets"),
        "model_versions",
        "assets",
        ["asset_id"],
        ["id"],
        ondelete="CASCADE",
    )
    op.drop_constraint(op.f("ck_model_versions_concept"), "model_versions", type_="check")
    op.create_check_constraint(
        op.f("ck_model_versions_concept"),
        "model_versions",
        "(source_type = 'concept' AND design_status = 'conceptual' AND asset_id IS NULL) OR (source_type = 'ifc' AND design_status = 'model_assisted' AND asset_id IS NOT NULL)",
    )
    op.add_column("elements", sa.Column("external_guid", sa.String(22), nullable=True))
    op.create_unique_constraint(
        op.f("uq_elements_snapshot_id_external_guid"), "elements", ["snapshot_id", "external_guid"]
    )
    op.drop_constraint(op.f("ck_quantities_unit"), "quantities", type_="check")
    op.create_check_constraint(
        op.f("ck_quantities_unit"), "quantities", "unit IN ('m', 'm2', 'm3', 'each')"
    )
    op.create_table(
        "ifc_import_jobs",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("project_id", sa.Uuid(), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("requested_by", sa.Uuid(), nullable=False),
        sa.Column("asset_id", sa.Uuid(), nullable=False),
        sa.Column("idempotency_key", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("source", sa.String(500), nullable=False),
        sa.Column("is_demo_data", sa.Boolean(), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("attempt", sa.Integer(), nullable=False),
        sa.Column("engine_version", sa.String(50), nullable=False),
        sa.Column("claim_token", sa.Uuid(), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("dispatched_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("error_code", sa.String(50), nullable=True),
        sa.Column("error_message", sa.String(500), nullable=True),
        sa.Column("warnings", sa.JSON(), nullable=False),
        sa.Column("model_version_id", sa.Uuid(), nullable=True),
        sa.Column("viewer_key", sa.String(36), nullable=True),
        sa.Column("viewer_hash", sa.String(64), nullable=True),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_ifc_import_jobs")),
        sa.UniqueConstraint(
            "project_id", "idempotency_key", name=op.f("uq_ifc_import_jobs_project_id")
        ),
        sa.UniqueConstraint("model_version_id", name=op.f("uq_ifc_import_jobs_model_version_id")),
        sa.CheckConstraint(
            "status IN ('queued','running','completed','failed')",
            name=op.f("ck_ifc_import_jobs_status"),
        ),
        sa.CheckConstraint("attempt BETWEEN 1 AND 3", name=op.f("ck_ifc_import_jobs_attempt")),
        sa.CheckConstraint(
            "(status = 'completed' AND model_version_id IS NOT NULL) OR (status <> 'completed' AND model_version_id IS NULL)",
            name=op.f("ck_ifc_import_jobs_publication"),
        ),
        sa.CheckConstraint(
            "((status = 'running' AND claim_token IS NOT NULL AND started_at IS NOT NULL AND finished_at IS NULL) OR (status <> 'running' AND claim_token IS NULL)) AND (status <> 'completed' OR (viewer_key IS NOT NULL AND viewer_hash IS NOT NULL AND finished_at IS NOT NULL))",
            name=op.f("ck_ifc_import_jobs_lifecycle"),
        ),
        *[
            sa.ForeignKeyConstraint(
                [column],
                [f"{table}.id"],
                name=op.f(f"fk_ifc_import_jobs_{column}_{table}"),
                ondelete=ondelete,
            )
            for column, table, ondelete in (
                ("project_id", "projects", "CASCADE"),
                ("organization_id", "organizations", None),
                ("requested_by", "users", None),
                ("asset_id", "assets", "CASCADE"),
                ("model_version_id", "model_versions", "CASCADE"),
            )
        ],
    )
    op.create_index(op.f("ix_ifc_import_jobs_project_id"), "ifc_import_jobs", ["project_id"])
    op.execute("""
        CREATE FUNCTION protect_ifc_scope() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            IF TG_TABLE_NAME = 'model_versions' THEN
                IF NEW.asset_id IS NOT NULL AND NOT EXISTS (SELECT 1 FROM assets WHERE id=NEW.asset_id AND project_id=NEW.project_id) THEN
                    RAISE EXCEPTION 'IFC asset must belong to project' USING ERRCODE='23514';
                END IF;
                RETURN NEW;
            END IF;
            IF TG_TABLE_NAME = 'assets' THEN
                IF EXISTS (SELECT 1 FROM ifc_import_jobs WHERE asset_id=OLD.id) OR EXISTS (SELECT 1 FROM model_versions WHERE asset_id=OLD.id) THEN
                    IF TG_OP='UPDATE' OR EXISTS (SELECT 1 FROM projects WHERE id=OLD.project_id) THEN
                        RAISE EXCEPTION 'immutable IFC source' USING ERRCODE='23514';
                    END IF;
                END IF;
                IF TG_OP='UPDATE' THEN RETURN NEW; END IF;
                RETURN OLD;
            END IF;
            IF TG_OP='DELETE' THEN
                IF EXISTS (SELECT 1 FROM projects WHERE id=OLD.project_id) THEN
                    RAISE EXCEPTION 'individual IFC job deletion forbidden' USING ERRCODE='23514';
                END IF;
                RETURN OLD;
            END IF;
            IF NOT EXISTS (SELECT 1 FROM projects WHERE id=NEW.project_id AND organization_id=NEW.organization_id)
               OR NOT EXISTS (SELECT 1 FROM assets WHERE id=NEW.asset_id AND project_id=NEW.project_id)
               OR (NEW.model_version_id IS NOT NULL AND NOT EXISTS (SELECT 1 FROM model_versions WHERE id=NEW.model_version_id AND project_id=NEW.project_id AND asset_id=NEW.asset_id AND source_type='ifc')) THEN
                RAISE EXCEPTION 'IFC job references must belong to project' USING ERRCODE='23514';
            END IF;
            IF TG_OP='UPDATE' THEN
                IF OLD.status='completed' OR ROW(NEW.id,NEW.created_at,NEW.project_id,NEW.asset_id,NEW.idempotency_key,NEW.name,NEW.source,NEW.is_demo_data,NEW.engine_version) IS DISTINCT FROM ROW(OLD.id,OLD.created_at,OLD.project_id,OLD.asset_id,OLD.idempotency_key,OLD.name,OLD.source,OLD.is_demo_data,OLD.engine_version) THEN
                    RAISE EXCEPTION 'immutable IFC job source/publication' USING ERRCODE='23514';
                END IF;
                IF NOT ((OLD.status='queued' AND NEW.status IN ('queued','running','failed') AND NEW.attempt=OLD.attempt)
                    OR (OLD.status='running' AND NEW.status IN ('completed','failed') AND NEW.attempt=OLD.attempt)
                    OR (OLD.status='failed' AND NEW.status='queued' AND NEW.attempt=OLD.attempt+1)) THEN
                    RAISE EXCEPTION 'invalid IFC job transition' USING ERRCODE='23514';
                END IF;
                IF ROW(NEW.requested_by,NEW.organization_id) IS DISTINCT FROM ROW(OLD.requested_by,OLD.organization_id) AND NOT (OLD.status='failed' AND NEW.status='queued') THEN
                    RAISE EXCEPTION 'requester can change only on explicit retry' USING ERRCODE='23514';
                END IF;
            END IF;
            RETURN NEW;
        END $$;
    """)
    op.execute(
        "CREATE TRIGGER scope_ifc_model BEFORE INSERT ON model_versions FOR EACH ROW EXECUTE FUNCTION protect_ifc_scope()"
    )
    op.execute(
        "CREATE TRIGGER immutable_ifc_source BEFORE UPDATE OR DELETE ON assets FOR EACH ROW EXECUTE FUNCTION protect_ifc_scope()"
    )
    op.execute(
        "CREATE TRIGGER scope_ifc_job BEFORE INSERT OR UPDATE OR DELETE ON ifc_import_jobs FOR EACH ROW EXECUTE FUNCTION protect_ifc_scope()"
    )


def downgrade():
    # IFC cannot be represented by P04. Remove only IFC roots and their dependent
    # estimates before restoring the concept-only schema; source files stay private.
    op.execute("DROP TRIGGER scope_ifc_job ON ifc_import_jobs")
    op.execute("DROP TRIGGER immutable_ifc_source ON assets")
    op.execute("DROP TRIGGER scope_ifc_model ON model_versions")
    op.drop_index(op.f("ix_ifc_import_jobs_project_id"), table_name="ifc_import_jobs")
    op.drop_table("ifc_import_jobs")
    guards = {
        "model_versions": "immutable_model_versions",
        "design_snapshots": "immutable_design_snapshots",
        "elements": "immutable_elements",
        "quantities": "immutable_quantities",
        "estimate_versions": "immutable_estimate_versions",
        "estimate_lines": "immutable_estimate_lines",
    }
    for table, trigger in guards.items():
        op.execute(f"ALTER TABLE {table} DISABLE TRIGGER {trigger}")
    op.execute(
        "DELETE FROM estimate_versions WHERE snapshot_id IN (SELECT s.id FROM design_snapshots s JOIN model_versions v ON v.id=s.model_version_id WHERE v.source_type='ifc')"
    )
    op.execute("DELETE FROM model_versions WHERE source_type='ifc'")
    for table, trigger in guards.items():
        op.execute(f"ALTER TABLE {table} ENABLE TRIGGER {trigger}")
    op.execute("DROP FUNCTION protect_ifc_scope()")
    op.drop_constraint(op.f("ck_quantities_unit"), "quantities", type_="check")
    op.create_check_constraint(op.f("ck_quantities_unit"), "quantities", "unit IN ('m2', 'm3')")
    op.drop_constraint(op.f("uq_elements_snapshot_id_external_guid"), "elements", type_="unique")
    op.drop_column("elements", "external_guid")
    op.drop_constraint(op.f("ck_model_versions_concept"), "model_versions", type_="check")
    op.create_check_constraint(
        op.f("ck_model_versions_concept"),
        "model_versions",
        "source_type = 'concept' AND design_status = 'conceptual'",
    )
    op.drop_constraint(
        op.f("fk_model_versions_asset_id_assets"), "model_versions", type_="foreignkey"
    )
    op.drop_column("model_versions", "asset_id")

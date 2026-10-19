"""Bounded native IFC edits: immutable source parent and proof on import jobs."""

import sqlalchemy as sa
from alembic import op

revision = "e34c19b70ad1"
down_revision = "a10e48b97c22"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("ifc_import_jobs", sa.Column("parent_version_id", sa.Uuid(), nullable=True))
    op.add_column("ifc_import_jobs", sa.Column("edit_provenance", sa.JSON(), nullable=True))
    op.create_foreign_key(
        "fk_ifc_import_jobs_project_id_model_versions",
        "ifc_import_jobs",
        "model_versions",
        ["project_id", "parent_version_id"],
        ["project_id", "id"],
        ondelete="CASCADE",
    )
    op.create_check_constraint(
        "edit_pair", "ifc_import_jobs", "(parent_version_id IS NULL) = (edit_provenance IS NULL)"
    )
    op.execute("""
    CREATE FUNCTION protect_ifc_edit() RETURNS trigger LANGUAGE plpgsql AS $$
    DECLARE source_hash text; edited_hash text; snapshot_hash text; p jsonb;
    BEGIN
      IF TG_OP='UPDATE' AND (NEW.parent_version_id IS DISTINCT FROM OLD.parent_version_id
        OR NEW.edit_provenance::jsonb IS DISTINCT FROM OLD.edit_provenance::jsonb) THEN
        RAISE EXCEPTION 'immutable IFC edit provenance' USING ERRCODE='23514';
      END IF;
      IF NEW.parent_version_id IS NOT NULL THEN
        SELECT a.sha256,s.content_hash INTO source_hash,snapshot_hash FROM model_versions v
          JOIN assets a ON a.id=v.asset_id AND a.project_id=v.project_id
          JOIN design_snapshots s ON s.model_version_id=v.id
          WHERE v.id=NEW.parent_version_id AND v.project_id=NEW.project_id AND v.source_type='ifc';
        SELECT sha256 INTO edited_hash FROM assets WHERE id=NEW.asset_id AND project_id=NEW.project_id;
        p:=NEW.edit_provenance::jsonb;
        IF source_hash IS NULL OR edited_hash IS NULL OR jsonb_typeof(p) IS DISTINCT FROM 'object'
          OR p->>'source_hash' IS DISTINCT FROM source_hash OR p->>'snapshot_hash' IS DISTINCT FROM snapshot_hash
          OR p->>'output_hash' IS DISTINCT FROM edited_hash OR edited_hash=source_hash
          OR jsonb_typeof(p->'translation_m') IS DISTINCT FROM 'array'
          OR jsonb_array_length(p->'translation_m')<>3
          OR EXISTS (SELECT 1 FROM jsonb_array_elements(p->'translation_m') WHERE jsonb_typeof(value)<>'number' OR abs(value::text::numeric)>10)
          OR NOT EXISTS (SELECT 1 FROM jsonb_array_elements(p->'translation_m') WHERE abs(value::text::numeric)>=0.0001)
          OR p->'validation'->>'native_version' IS DISTINCT FROM '0.9.0'
          OR p->'validation'->>'quantity_engine' IS DISTINCT FROM 'ifc-import/1.0.0'
          OR p->'validation'->>'structural_analysis' IS DISTINCT FROM 'unsupported'
          OR p->'validation'->'authored_quantities_unchanged' IS DISTINCT FROM 'true'::jsonb
          OR p->'validation'->'topology_unchanged' IS DISTINCT FROM 'true'::jsonb
          OR (p->'validation'->>'vertex_tolerance_m')::numeric IS DISTINCT FROM 0.0000001
          OR jsonb_typeof(p->'validation'->'max_vertex_error_m') IS DISTINCT FROM 'number'
          OR (p->'validation'->>'max_vertex_error_m')::numeric NOT BETWEEN 0 AND 0.0000001
          OR p->>'engine_version' IS DISTINCT FROM 'ifc-column-translation/1.0.0'
          OR p->>'source_model_version_id' IS DISTINCT FROM NEW.parent_version_id::text
          OR p->>'status' IS DISTINCT FROM 'validated' OR p->>'review_status' IS DISTINCT FROM 'needs_review'
          OR p->'confirm_human_review' IS DISTINCT FROM 'true'::jsonb
          OR char_length(btrim(coalesce(p->>'reason',''))) NOT BETWEEN 1 AND 1000
          OR coalesce(p->>'proof_hash','') !~ '^[a-f0-9]{64}$'
          OR NOT EXISTS (SELECT 1 FROM elements e JOIN design_snapshots s ON s.id=e.snapshot_id
             WHERE s.model_version_id=NEW.parent_version_id AND e.id::text=p->>'element_id' AND e.element_type='IfcColumn')
          OR (NEW.model_version_id IS NOT NULL AND NOT EXISTS (SELECT 1 FROM model_versions
             WHERE id=NEW.model_version_id AND parent_version_id=NEW.parent_version_id)) THEN
          RAISE EXCEPTION 'IFC edit proof must match native source and new artifact within project' USING ERRCODE='23514';
        END IF;
      END IF;
      RETURN NEW;
    END $$;
    """)
    op.execute(
        "CREATE TRIGGER scope_ifc_edit BEFORE INSERT OR UPDATE ON ifc_import_jobs FOR EACH ROW EXECUTE FUNCTION protect_ifc_edit()"
    )


def downgrade():
    op.execute("DROP TRIGGER scope_ifc_edit ON ifc_import_jobs")
    op.execute("DROP FUNCTION protect_ifc_edit()")
    op.drop_constraint(op.f("ck_ifc_import_jobs_edit_pair"), "ifc_import_jobs", type_="check")
    op.drop_constraint(
        "fk_ifc_import_jobs_project_id_model_versions", "ifc_import_jobs", type_="foreignkey"
    )
    op.drop_column("ifc_import_jobs", "edit_provenance")
    op.drop_column("ifc_import_jobs", "parent_version_id")

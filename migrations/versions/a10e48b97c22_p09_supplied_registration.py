"""p09.2a supplied-calibration registrations and immutable human review"""

import re

import sqlalchemy as sa
from alembic import op

revision = "a10e48b97c22"
down_revision = "c19f0e74a2b1"
branch_labels = None
depends_on = None


def identity():
    return [
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column("project_id", sa.Uuid(), nullable=False),
        sa.Column("ordinal", sa.Integer(), nullable=False),
        sa.Column("actor_id", sa.Uuid(), nullable=False),
        sa.Column("actor_email", sa.String(320), nullable=False),
        sa.Column("actor_role", sa.String(20), nullable=False),
        sa.Column("engine_version", sa.String(80), nullable=False),
        sa.Column("content_hash", sa.String(64), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["actor_id"], ["users.id"]),
        sa.CheckConstraint("content_hash ~ '^[a-f0-9]{64}$'", name="hash"),
    ]


def upgrade():
    op.create_table(
        "site_registrations",
        *identity(),
        sa.Column("observation_id", sa.Uuid(), nullable=False),
        sa.Column("model_version_id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("calibration", sa.JSON(), nullable=False),
        sa.Column("result", sa.JSON(), nullable=False),
        sa.Column("provenance", sa.JSON(), nullable=False),
        sa.ForeignKeyConstraint(["observation_id"], ["site_observations.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["model_version_id"], ["model_versions.id"], ondelete="CASCADE"),
        sa.UniqueConstraint("project_id", "ordinal"),
        sa.CheckConstraint("ordinal BETWEEN 1 AND 200", name="ordinal"),
        sa.CheckConstraint("actor_role IN ('admin','manager','editor')", name="actor_role"),
        sa.CheckConstraint("char_length(btrim(name)) BETWEEN 1 AND 200", name="name"),
    )
    op.create_index("ix_site_registrations_project_id", "site_registrations", ["project_id"])
    op.create_table(
        "site_registration_reviews",
        *identity(),
        sa.Column("registration_id", sa.Uuid(), nullable=False),
        sa.Column("decision", sa.String(20), nullable=False),
        sa.Column("comment", sa.String(2000), nullable=False),
        sa.Column("confirm_review", sa.Boolean(), nullable=False),
        sa.Column("previous_review_id", sa.Uuid(), nullable=True),
        sa.Column("registration_hash", sa.String(64), nullable=False),
        sa.Column("previous_review_hash", sa.String(64), nullable=True),
        sa.Column("status_after", sa.String(20), nullable=False),
        sa.ForeignKeyConstraint(["registration_id"], ["site_registrations.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["previous_review_id"], ["site_registration_reviews.id"], ondelete="CASCADE"
        ),
        sa.UniqueConstraint("registration_id", "ordinal"),
        sa.CheckConstraint("ordinal BETWEEN 1 AND 500", name="ordinal"),
        sa.CheckConstraint("actor_role IN ('admin','manager','reviewer')", name="actor_role"),
        sa.CheckConstraint("decision IN ('comment','verify','reject')", name="decision"),
        sa.CheckConstraint("status_after IN ('needs_review','verified','rejected')", name="status"),
        sa.CheckConstraint("decision <> 'verify' OR confirm_review", name="confirm_verification"),
        sa.CheckConstraint("char_length(btrim(comment)) BETWEEN 1 AND 2000", name="comment"),
    )
    op.create_index(
        "ix_site_registration_reviews_project_id", "site_registration_reviews", ["project_id"]
    )
    op.create_index(
        "ix_site_registration_reviews_registration_id",
        "site_registration_reviews",
        ["registration_id"],
    )
    statements = """
        CREATE FUNCTION protect_site_registration() RETURNS trigger LANGUAGE plpgsql AS $$
        DECLARE actual_role text; observation site_observations%ROWTYPE; source record;
            p jsonb; r jsonb; c jsonb; point jsonb; field text; vector jsonb;
            next_ordinal integer; total integer; projected integer;
        BEGIN
            IF TG_OP='UPDATE' THEN
                RAISE EXCEPTION 'immutable site registration' USING ERRCODE='23514';
            END IF;
            IF TG_OP='DELETE' THEN
                IF EXISTS (SELECT 1 FROM projects WHERE id=OLD.project_id) THEN
                    RAISE EXCEPTION 'individual site registration deletion forbidden' USING ERRCODE='23514';
                END IF;
                RETURN OLD;
            END IF;
            PERFORM 1 FROM projects WHERE id=NEW.project_id FOR UPDATE;
            actual_role := site_actor_role(NEW.project_id,NEW.actor_id);
            IF actual_role IS NULL OR actual_role NOT IN ('admin','manager','editor')
                OR NEW.actor_role IS DISTINCT FROM actual_role
                OR NEW.actor_email IS DISTINCT FROM (SELECT email FROM users WHERE id=NEW.actor_id) THEN
                RAISE EXCEPTION 'registration actor must have current project write access' USING ERRCODE='23514';
            END IF;
            SELECT coalesce(max(ordinal),0)+1 INTO next_ordinal FROM site_registrations WHERE project_id=NEW.project_id;
            IF NEW.ordinal <> next_ordinal OR next_ordinal>200 OR NEW.engine_version<>'sitetwin-registration/1.0.0' THEN
                RAISE EXCEPTION 'registration ordinal or engine unsupported' USING ERRCODE='23514';
            END IF;
            SELECT * INTO observation FROM site_observations WHERE id=NEW.observation_id AND project_id=NEW.project_id;
            SELECT s.id AS snapshot_id,s.content_hash AS snapshot_hash,a.sha256 AS source_hash,
                j.viewer_hash,j.is_demo_data,s.parameters,s.engine_version
                INTO source FROM model_versions v
                JOIN design_snapshots s ON s.model_version_id=v.id
                JOIN assets a ON a.id=v.asset_id AND a.project_id=v.project_id
                JOIN ifc_import_jobs j ON j.model_version_id=v.id AND j.asset_id=a.id AND j.project_id=v.project_id AND j.status='completed'
                WHERE v.id=NEW.model_version_id AND v.project_id=NEW.project_id AND v.source_type='ifc';
            p:=NEW.provenance::jsonb; r:=NEW.result::jsonb; c:=NEW.calibration::jsonb;
            IF observation.id IS NULL OR source.snapshot_id IS NULL OR source.engine_version<>'ifc-import/1.0.0'
                OR jsonb_typeof(p) IS DISTINCT FROM 'object'
                OR p->>'observation_hash' IS DISTINCT FROM observation.content_hash
                OR p->>'photo_source_hash' IS DISTINCT FROM observation.photo->>'source_hash'
                OR p->>'photo_preview_hash' IS DISTINCT FROM observation.photo->>'preview_hash'
                OR p->'image_width' IS DISTINCT FROM observation.photo::jsonb->'width'
                OR p->'image_height' IS DISTINCT FROM observation.photo::jsonb->'height'
                OR (p->>'snapshot_id')::uuid IS DISTINCT FROM source.snapshot_id
                OR p->>'snapshot_hash' IS DISTINCT FROM source.snapshot_hash
                OR p->>'ifc_source_hash' IS DISTINCT FROM source.source_hash
                OR p->>'viewer_hash' IS DISTINCT FROM source.viewer_hash
                OR (p->'photo_is_demo_data') IS DISTINCT FROM to_jsonb(observation.is_demo_data)
                OR (p->'model_is_demo_data') IS DISTINCT FROM to_jsonb(source.is_demo_data)
                OR source.parameters->>'source_hash' IS DISTINCT FROM source.source_hash
                OR source.parameters->>'viewer_hash' IS DISTINCT FROM source.viewer_hash THEN
                RAISE EXCEPTION 'registration sources and frozen provenance must be coherent within project' USING ERRCODE='23514';
            END IF;
            IF jsonb_typeof(c) IS DISTINCT FROM 'object' OR c->>'model' IS DISTINCT FROM 'rectified_pinhole'
                OR c->'confirm_preview_coordinates' IS DISTINCT FROM 'true'::jsonb
                OR jsonb_typeof(r->'points') IS DISTINCT FROM 'array'
                OR jsonb_array_length(r->'points') NOT BETWEEN 4 AND 24 THEN
                RAISE EXCEPTION 'registration requires explicit calibration and bounded correspondences' USING ERRCODE='23514';
            END IF;
            FOREACH field IN ARRAY ARRAY['fx_px','fy_px','cx_px','cy_px'] LOOP
                IF jsonb_typeof(c->field) IS DISTINCT FROM 'number' THEN
                    RAISE EXCEPTION 'registration calibration numbers required' USING ERRCODE='23514';
                END IF;
            END LOOP;
            IF (c->>'fx_px')::numeric<=0 OR (c->>'fx_px')::numeric>100000
                OR (c->>'fy_px')::numeric<=0 OR (c->>'fy_px')::numeric>100000
                OR (c->>'cx_px')::numeric<0 OR (c->>'cx_px')::numeric>=(p->>'image_width')::integer
                OR (c->>'cy_px')::numeric<0 OR (c->>'cy_px')::numeric>=(p->>'image_height')::integer THEN
                RAISE EXCEPTION 'registration intrinsics must fit canonical preview' USING ERRCODE='23514';
            END IF;
            SELECT count(*),count(*) FILTER (WHERE value->>'status'='projected') INTO total,projected FROM jsonb_array_elements(r->'points');
            IF jsonb_typeof(r->'projected_count') IS DISTINCT FROM 'number' OR jsonb_typeof(r->'unsupported_count') IS DISTINCT FROM 'number'
                OR (r->>'projected_count')::numeric IS DISTINCT FROM projected::numeric
                OR (r->>'unsupported_count')::numeric IS DISTINCT FROM (total-projected)::numeric
                OR (SELECT count(DISTINCT value->>'label') FROM jsonb_array_elements(r->'points'))<>total
                OR (SELECT count(DISTINCT ((value->>'element_id')::uuid,(value->>'vertex_index')::integer)) FROM jsonb_array_elements(r->'points'))<>total THEN
                RAISE EXCEPTION 'registration projection coverage and unique reference identities required' USING ERRCODE='23514';
            END IF;
            IF total<>projected AND (r->'rmse_px' IS DISTINCT FROM 'null'::jsonb OR r->'max_residual_px' IS DISTINCT FROM 'null'::jsonb) THEN
                RAISE EXCEPTION 'unsupported registration aggregates must remain unavailable' USING ERRCODE='23514';
            END IF;
            IF total=projected AND (jsonb_typeof(r->'rmse_px') IS DISTINCT FROM 'number' OR jsonb_typeof(r->'max_residual_px') IS DISTINCT FROM 'number') THEN
                RAISE EXCEPTION 'complete registration requires aggregate diagnostics' USING ERRCODE='23514';
            END IF;
            FOR point IN SELECT value FROM jsonb_array_elements(r->'points') LOOP
                IF NOT EXISTS (SELECT 1 FROM elements WHERE id=(point->>'element_id')::uuid AND snapshot_id=source.snapshot_id)
                    OR jsonb_typeof(point->'label') IS DISTINCT FROM 'string' OR char_length(btrim(point->>'label')) NOT BETWEEN 1 AND 100
                    OR jsonb_typeof(point->'vertex_index') IS DISTINCT FROM 'number' OR (point->>'vertex_index') !~ '^[0-9]+$'
                    OR (point->>'vertex_index')::numeric NOT BETWEEN 0 AND 249999
                    OR point->>'status' IS NULL OR point->>'status' NOT IN ('projected','outside_image','behind_camera') THEN
                    RAISE EXCEPTION 'registration references must belong to selected IFC snapshot' USING ERRCODE='23514';
                END IF;
                FOREACH field IN ARRAY ARRAY['world_point_m','camera_point_m','observed_pixel'] LOOP
                    vector:=point->field;
                    IF jsonb_typeof(vector) IS DISTINCT FROM 'array' OR jsonb_array_length(vector)<>(CASE field WHEN 'observed_pixel' THEN 2 ELSE 3 END)
                        OR EXISTS (SELECT 1 FROM jsonb_array_elements(vector) WHERE jsonb_typeof(value)<>'number') THEN
                        RAISE EXCEPTION 'registration reference vectors require explicit numeric coordinates' USING ERRCODE='23514';
                    END IF;
                END LOOP;
                IF (point->'observed_pixel'->>0)::numeric<0 OR (point->'observed_pixel'->>0)::numeric>=(p->>'image_width')::integer
                    OR (point->'observed_pixel'->>1)::numeric<0 OR (point->'observed_pixel'->>1)::numeric>=(p->>'image_height')::integer THEN
                    RAISE EXCEPTION 'registration observed pixel must be within canonical preview' USING ERRCODE='23514';
                END IF;
                IF point->>'status'='behind_camera' THEN
                    IF point->'projected_pixel' IS DISTINCT FROM 'null'::jsonb OR point->'residual_px' IS DISTINCT FROM 'null'::jsonb THEN
                        RAISE EXCEPTION 'behind-camera evidence must retain unavailable projection' USING ERRCODE='23514';
                    END IF;
                ELSIF jsonb_typeof(point->'projected_pixel') IS DISTINCT FROM 'array' OR jsonb_array_length(point->'projected_pixel')<>2
                    OR EXISTS (SELECT 1 FROM jsonb_array_elements(point->'projected_pixel') WHERE jsonb_typeof(value)<>'number')
                    OR jsonb_typeof(point->'residual_px') IS DISTINCT FROM 'number'
                    OR (point->>'residual_px')::numeric<0 THEN
                    RAISE EXCEPTION 'front-facing evidence requires projection diagnostics' USING ERRCODE='23514';
                END IF;
            END LOOP;
            RETURN NEW;
        END $$;
        CREATE TRIGGER immutable_site_registrations BEFORE INSERT OR UPDATE OR DELETE ON site_registrations
            FOR EACH ROW EXECUTE FUNCTION protect_site_registration();
        CREATE FUNCTION protect_site_registration_review() RETURNS trigger LANGUAGE plpgsql AS $$
        DECLARE registration site_registrations%ROWTYPE; previous site_registration_reviews%ROWTYPE;
            actual_role text; expected_status text;
        BEGIN
            IF TG_OP='UPDATE' THEN
                RAISE EXCEPTION 'immutable registration review' USING ERRCODE='23514';
            END IF;
            IF TG_OP='DELETE' THEN
                IF EXISTS (SELECT 1 FROM projects WHERE id=OLD.project_id) THEN
                    RAISE EXCEPTION 'individual registration review deletion forbidden' USING ERRCODE='23514';
                END IF;
                RETURN OLD;
            END IF;
            PERFORM 1 FROM projects WHERE id=NEW.project_id FOR UPDATE;
            actual_role:=site_actor_role(NEW.project_id,NEW.actor_id);
            IF actual_role IS NULL OR actual_role NOT IN ('admin','manager','reviewer') OR NEW.actor_role IS DISTINCT FROM actual_role
                OR NEW.actor_email IS DISTINCT FROM (SELECT email FROM users WHERE id=NEW.actor_id) THEN
                RAISE EXCEPTION 'registration reviewer must have current project review access' USING ERRCODE='23514';
            END IF;
            SELECT * INTO registration FROM site_registrations WHERE id=NEW.registration_id AND project_id=NEW.project_id;
            IF registration.id IS NULL OR NEW.registration_hash IS DISTINCT FROM registration.content_hash OR NEW.engine_version IS DISTINCT FROM registration.engine_version THEN
                RAISE EXCEPTION 'registration review source must be coherent within project' USING ERRCODE='23514';
            END IF;
            SELECT * INTO previous FROM site_registration_reviews WHERE registration_id=NEW.registration_id ORDER BY ordinal DESC LIMIT 1;
            IF NEW.ordinal<>coalesce(previous.ordinal,0)+1 OR NEW.previous_review_id IS DISTINCT FROM previous.id OR NEW.previous_review_hash IS DISTINCT FROM previous.content_hash THEN
                RAISE EXCEPTION 'registration review must append to current chain' USING ERRCODE='23514';
            END IF;
            expected_status:=CASE NEW.decision WHEN 'verify' THEN 'verified' WHEN 'reject' THEN 'rejected' ELSE coalesce(previous.status_after,'needs_review') END;
            IF NEW.status_after IS DISTINCT FROM expected_status OR (NEW.decision='verify' AND (NOT NEW.confirm_review OR (registration.result->>'unsupported_count')::integer<>0)) THEN
                RAISE EXCEPTION 'registration verification requires supported evidence and confirmation' USING ERRCODE='23514';
            END IF;
            RETURN NEW;
        END $$;
        CREATE TRIGGER immutable_site_registration_reviews BEFORE INSERT OR UPDATE OR DELETE ON site_registration_reviews
            FOR EACH ROW EXECUTE FUNCTION protect_site_registration_review();
    """
    for statement in re.split(r";\s*(?=CREATE (?:FUNCTION|TRIGGER)\b)", statements):
        op.execute(statement)


def downgrade():
    op.drop_table("site_registration_reviews")
    op.execute("DROP FUNCTION protect_site_registration_review()")
    op.drop_table("site_registrations")
    op.execute("DROP FUNCTION protect_site_registration()")

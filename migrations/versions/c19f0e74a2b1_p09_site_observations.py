"""p09.1 immutable private photo observations and human review chains"""

import re

import sqlalchemy as sa
from alembic import op

revision = "c19f0e74a2b1"
down_revision = "258470ad9b63"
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
        "site_observations",
        *identity(),
        sa.Column("observed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("location", sa.String(200), nullable=False),
        sa.Column("description", sa.String(2000), nullable=False),
        sa.Column("is_demo_data", sa.Boolean(), nullable=False),
        sa.Column("source_key", sa.Uuid(), nullable=False),
        sa.Column("preview_key", sa.Uuid(), nullable=False),
        sa.Column("photo", sa.JSON(), nullable=False),
        sa.UniqueConstraint("project_id", "ordinal"),
        sa.UniqueConstraint("source_key"),
        sa.UniqueConstraint("preview_key"),
        sa.CheckConstraint("ordinal BETWEEN 1 AND 200", name="ordinal"),
        sa.CheckConstraint("actor_role IN ('admin','manager','editor')", name="actor_role"),
        sa.CheckConstraint("char_length(btrim(location)) BETWEEN 1 AND 200", name="location"),
        sa.CheckConstraint(
            "char_length(btrim(description)) BETWEEN 1 AND 2000", name="description"
        ),
        sa.CheckConstraint("source_key <> preview_key", name="distinct_files"),
    )
    op.create_index("ix_site_observations_project_id", "site_observations", ["project_id"])
    op.create_table(
        "site_observation_reviews",
        *identity(),
        sa.Column("observation_id", sa.Uuid(), nullable=False),
        sa.Column("decision", sa.String(20), nullable=False),
        sa.Column("comment", sa.String(2000), nullable=False),
        sa.Column("confirm_review", sa.Boolean(), nullable=False),
        sa.Column("previous_review_id", sa.Uuid(), nullable=True),
        sa.Column("observation_hash", sa.String(64), nullable=False),
        sa.Column("previous_review_hash", sa.String(64), nullable=True),
        sa.Column("status_after", sa.String(20), nullable=False),
        sa.ForeignKeyConstraint(["observation_id"], ["site_observations.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["previous_review_id"], ["site_observation_reviews.id"], ondelete="CASCADE"
        ),
        sa.UniqueConstraint("observation_id", "ordinal"),
        sa.CheckConstraint("ordinal BETWEEN 1 AND 500", name="ordinal"),
        sa.CheckConstraint("actor_role IN ('admin','manager','reviewer')", name="actor_role"),
        sa.CheckConstraint("decision IN ('comment','verify','reject')", name="decision"),
        sa.CheckConstraint("status_after IN ('needs_review','verified','rejected')", name="status"),
        sa.CheckConstraint("decision <> 'verify' OR confirm_review", name="confirm_verification"),
        sa.CheckConstraint("char_length(btrim(comment)) BETWEEN 1 AND 2000", name="comment"),
    )
    op.create_index(
        "ix_site_observation_reviews_project_id", "site_observation_reviews", ["project_id"]
    )
    op.create_index(
        "ix_site_observation_reviews_observation_id", "site_observation_reviews", ["observation_id"]
    )
    statements = """
        CREATE FUNCTION site_actor_role(project uuid, actor uuid) RETURNS text
        LANGUAGE sql STABLE AS $$
            SELECT CASE WHEN m.role='admin' THEN 'admin' ELSE pm.role END
            FROM projects p JOIN memberships m ON m.organization_id=p.organization_id
            LEFT JOIN project_memberships pm ON pm.project_id=p.id AND pm.user_id=m.user_id
            WHERE p.id=project AND m.user_id=actor
        $$;
        CREATE FUNCTION protect_site_observation() RETURNS trigger LANGUAGE plpgsql AS $$
        DECLARE actual_role text; photo jsonb; next_ordinal integer; field text;
        BEGIN
            IF TG_OP='UPDATE' THEN
                RAISE EXCEPTION 'immutable site observation' USING ERRCODE='23514';
            END IF;
            IF TG_OP='DELETE' THEN
                IF EXISTS (SELECT 1 FROM projects WHERE id=OLD.project_id) THEN
                    RAISE EXCEPTION 'individual site observation deletion forbidden' USING ERRCODE='23514';
                END IF;
                RETURN OLD;
            END IF;
            PERFORM 1 FROM projects WHERE id=NEW.project_id FOR UPDATE;
            actual_role := site_actor_role(NEW.project_id,NEW.actor_id);
            IF actual_role IS NULL OR actual_role NOT IN ('admin','manager','editor')
                OR NEW.actor_role IS DISTINCT FROM actual_role
                OR NEW.actor_email IS DISTINCT FROM (SELECT email FROM users WHERE id=NEW.actor_id) THEN
                RAISE EXCEPTION 'site observation actor must have current write access' USING ERRCODE='23514';
            END IF;
            SELECT coalesce(max(ordinal),0)+1 INTO next_ordinal FROM site_observations WHERE project_id=NEW.project_id;
            IF NEW.ordinal <> next_ordinal OR next_ordinal>200 OR NEW.engine_version <> 'sitetwin-photo/1.0.0' THEN
                RAISE EXCEPTION 'site observation ordinal or engine unsupported' USING ERRCODE='23514';
            END IF;
            photo := NEW.photo::jsonb;
            IF jsonb_typeof(photo) IS DISTINCT FROM 'object'
                OR jsonb_object_length_site(photo) <> 10
                OR NOT (photo ?& ARRAY['source_filename','source_media_type','source_size_bytes','source_hash','preview_media_type','preview_size_bytes','preview_hash','width','height','orientation_applied']) THEN
                RAISE EXCEPTION 'site photograph requires complete bounded provenance' USING ERRCODE='23514';
            END IF;
            FOREACH field IN ARRAY ARRAY['source_hash','preview_hash'] LOOP
                IF jsonb_typeof(photo->field) IS DISTINCT FROM 'string'
                    OR (photo->>field) !~ '^[a-f0-9]{64}$' THEN
                    RAISE EXCEPTION 'site photograph hash invalid' USING ERRCODE='23514';
                END IF;
            END LOOP;
            FOREACH field IN ARRAY ARRAY['width','height','source_size_bytes','preview_size_bytes'] LOOP
                IF jsonb_typeof(photo->field) IS DISTINCT FROM 'number'
                    OR (photo->>field) !~ '^[0-9]+$' THEN
                    RAISE EXCEPTION 'site photograph dimensions and sizes must be integers' USING ERRCODE='23514';
                END IF;
            END LOOP;
            IF (photo->>'source_size_bytes')::bigint NOT BETWEEN 1 AND 5242880
                OR (photo->>'preview_size_bytes')::bigint NOT BETWEEN 1 AND 33554432
                OR (photo->>'width')::bigint NOT BETWEEN 1 AND 4096
                OR (photo->>'height')::bigint NOT BETWEEN 1 AND 4096
                OR (photo->>'width')::bigint*(photo->>'height')::bigint>12000000
                OR jsonb_typeof(photo->'source_media_type') IS DISTINCT FROM 'string'
                OR photo->>'source_media_type' NOT IN ('image/jpeg','image/png')
                OR photo->>'preview_media_type' IS DISTINCT FROM 'image/png'
                OR jsonb_typeof(photo->'orientation_applied') IS DISTINCT FROM 'boolean'
                OR jsonb_typeof(photo->'source_filename') IS DISTINCT FROM 'string'
                OR char_length(photo->>'source_filename') NOT BETWEEN 1 AND 200 THEN
                RAISE EXCEPTION 'site photograph exceeds its supported scope' USING ERRCODE='23514';
            END IF;
            PERFORM pg_advisory_xact_lock(hashtextextended(least(NEW.source_key::text,NEW.preview_key::text),0));
            PERFORM pg_advisory_xact_lock(hashtextextended(greatest(NEW.source_key::text,NEW.preview_key::text),0));
            IF EXISTS (SELECT 1 FROM site_observations WHERE source_key IN (NEW.source_key,NEW.preview_key)
                OR preview_key IN (NEW.source_key,NEW.preview_key)) THEN
                RAISE EXCEPTION 'site photographs cannot reuse another observation storage keys' USING ERRCODE='23514';
            END IF;
            RETURN NEW;
        END $$;
        CREATE TRIGGER immutable_site_observations BEFORE INSERT OR UPDATE OR DELETE ON site_observations
            FOR EACH ROW EXECUTE FUNCTION protect_site_observation();
        CREATE FUNCTION protect_site_review() RETURNS trigger LANGUAGE plpgsql AS $$
        DECLARE observation site_observations%ROWTYPE; previous site_observation_reviews%ROWTYPE;
            actual_role text; expected_status text;
        BEGIN
            IF TG_OP='UPDATE' THEN
                RAISE EXCEPTION 'immutable site observation review' USING ERRCODE='23514';
            END IF;
            IF TG_OP='DELETE' THEN
                IF EXISTS (SELECT 1 FROM projects WHERE id=OLD.project_id) THEN
                    RAISE EXCEPTION 'individual site review deletion forbidden' USING ERRCODE='23514';
                END IF;
                RETURN OLD;
            END IF;
            PERFORM 1 FROM projects WHERE id=NEW.project_id FOR UPDATE;
            actual_role := site_actor_role(NEW.project_id,NEW.actor_id);
            IF actual_role IS NULL OR actual_role NOT IN ('admin','manager','reviewer')
                OR NEW.actor_role IS DISTINCT FROM actual_role
                OR NEW.actor_email IS DISTINCT FROM (SELECT email FROM users WHERE id=NEW.actor_id) THEN
                RAISE EXCEPTION 'site review actor must have current review access' USING ERRCODE='23514';
            END IF;
            SELECT * INTO observation FROM site_observations WHERE id=NEW.observation_id AND project_id=NEW.project_id;
            IF observation.id IS NULL OR NEW.observation_hash IS DISTINCT FROM observation.content_hash
                OR NEW.engine_version IS DISTINCT FROM observation.engine_version THEN
                RAISE EXCEPTION 'site review observation must belong to project with coherent provenance' USING ERRCODE='23514';
            END IF;
            SELECT * INTO previous FROM site_observation_reviews WHERE observation_id=NEW.observation_id ORDER BY ordinal DESC LIMIT 1;
            IF NEW.ordinal <> coalesce(previous.ordinal,0)+1
                OR NEW.previous_review_id IS DISTINCT FROM previous.id
                OR NEW.previous_review_hash IS DISTINCT FROM previous.content_hash THEN
                RAISE EXCEPTION 'site review must append to current chain' USING ERRCODE='23514';
            END IF;
            expected_status := CASE NEW.decision WHEN 'verify' THEN 'verified' WHEN 'reject' THEN 'rejected'
                ELSE coalesce(previous.status_after,'needs_review') END;
            IF NEW.status_after IS DISTINCT FROM expected_status THEN
                RAISE EXCEPTION 'site review status must follow decisive history' USING ERRCODE='23514';
            END IF;
            RETURN NEW;
        END $$;
        CREATE TRIGGER immutable_site_observation_reviews BEFORE INSERT OR UPDATE OR DELETE ON site_observation_reviews
            FOR EACH ROW EXECUTE FUNCTION protect_site_review();
    """
    # Keep the schema self-contained without extensions; JSON object key counts
    # are a set-returning built-in query, not PostgreSQL's nonexistent object_length.
    statements = statements.replace(
        "jsonb_object_length_site(photo)", "(SELECT count(*) FROM jsonb_object_keys(photo))"
    )
    for statement in re.split(r";\s*(?=CREATE (?:FUNCTION|TRIGGER)\b)", statements):
        op.execute(statement)


def downgrade():
    op.drop_table("site_observation_reviews")
    op.execute("DROP FUNCTION protect_site_review()")
    op.drop_table("site_observations")
    op.execute("DROP FUNCTION protect_site_observation()")
    op.execute("DROP FUNCTION site_actor_role(uuid,uuid)")

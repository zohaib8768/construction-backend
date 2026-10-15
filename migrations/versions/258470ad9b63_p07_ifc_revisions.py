"""p07 immutable IFC comparisons and append-only review chains"""

import re

import sqlalchemy as sa
from alembic import op

revision = "258470ad9b63"
down_revision = "76ac6215b094"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "ifc_comparisons",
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
        sa.Column("before_model_version_id", sa.Uuid(), nullable=False),
        sa.Column("after_model_version_id", sa.Uuid(), nullable=False),
        sa.Column("actor_id", sa.Uuid(), nullable=False),
        sa.Column("actor_email", sa.String(320), nullable=False),
        sa.Column("actor_role", sa.String(20), nullable=False),
        sa.Column("engine_version", sa.String(80), nullable=False),
        sa.Column("content_hash", sa.String(64), nullable=False),
        sa.Column("result", sa.JSON(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_ifc_comparisons")),
        sa.UniqueConstraint("project_id", "ordinal", name=op.f("uq_ifc_comparisons_project_id")),
        sa.CheckConstraint("ordinal > 0", name=op.f("ck_ifc_comparisons_ordinal")),
        sa.CheckConstraint(
            "before_model_version_id <> after_model_version_id",
            name=op.f("ck_ifc_comparisons_distinct_sources"),
        ),
        sa.CheckConstraint(
            "actor_role IN ('admin','manager','editor')", name=op.f("ck_ifc_comparisons_actor_role")
        ),
        sa.CheckConstraint(
            "char_length(btrim(name)) BETWEEN 1 AND 200", name=op.f("ck_ifc_comparisons_name")
        ),
        sa.CheckConstraint("content_hash ~ '^[a-f0-9]{64}$'", name=op.f("ck_ifc_comparisons_hash")),
        sa.ForeignKeyConstraint(
            ["project_id"],
            ["projects.id"],
            ondelete="CASCADE",
            name=op.f("fk_ifc_comparisons_project_id_projects"),
        ),
        sa.ForeignKeyConstraint(
            ["before_model_version_id"],
            ["model_versions.id"],
            ondelete="CASCADE",
            name=op.f("fk_ifc_comparisons_before_model_version_id_model_versions"),
        ),
        sa.ForeignKeyConstraint(
            ["after_model_version_id"],
            ["model_versions.id"],
            ondelete="CASCADE",
            name=op.f("fk_ifc_comparisons_after_model_version_id_model_versions"),
        ),
        sa.ForeignKeyConstraint(
            ["actor_id"], ["users.id"], name=op.f("fk_ifc_comparisons_actor_id_users")
        ),
    )
    op.create_index(op.f("ix_ifc_comparisons_project_id"), "ifc_comparisons", ["project_id"])
    op.create_table(
        "ifc_comparison_reviews",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("project_id", sa.Uuid(), nullable=False),
        sa.Column("comparison_id", sa.Uuid(), nullable=False),
        sa.Column("ordinal", sa.Integer(), nullable=False),
        sa.Column("actor_id", sa.Uuid(), nullable=False),
        sa.Column("actor_email", sa.String(320), nullable=False),
        sa.Column("actor_role", sa.String(20), nullable=False),
        sa.Column("decision", sa.String(20), nullable=False),
        sa.Column("comment", sa.String(2000), nullable=False),
        sa.Column("confirm_review", sa.Boolean(), nullable=False),
        sa.Column("previous_review_id", sa.Uuid(), nullable=True),
        sa.Column("comparison_hash", sa.String(64), nullable=False),
        sa.Column("previous_review_hash", sa.String(64), nullable=True),
        sa.Column("status_after", sa.String(20), nullable=False),
        sa.Column("report_version", sa.String(80), nullable=False),
        sa.Column("content_hash", sa.String(64), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_ifc_comparison_reviews")),
        sa.UniqueConstraint(
            "comparison_id", "ordinal", name=op.f("uq_ifc_comparison_reviews_comparison_id")
        ),
        sa.CheckConstraint(
            "ordinal > 0 AND ordinal <= 500", name=op.f("ck_ifc_comparison_reviews_ordinal")
        ),
        sa.CheckConstraint(
            "decision IN ('comment','request_changes','approve')",
            name=op.f("ck_ifc_comparison_reviews_decision"),
        ),
        sa.CheckConstraint(
            "status_after IN ('needs_review','request_changes','approved')",
            name=op.f("ck_ifc_comparison_reviews_status"),
        ),
        sa.CheckConstraint(
            "actor_role IN ('admin','manager','reviewer')",
            name=op.f("ck_ifc_comparison_reviews_actor_role"),
        ),
        sa.CheckConstraint(
            "decision <> 'approve' OR confirm_review",
            name=op.f("ck_ifc_comparison_reviews_confirm_approval"),
        ),
        sa.CheckConstraint(
            "char_length(btrim(comment)) BETWEEN 1 AND 2000",
            name=op.f("ck_ifc_comparison_reviews_comment"),
        ),
        sa.CheckConstraint(
            "content_hash ~ '^[a-f0-9]{64}$'", name=op.f("ck_ifc_comparison_reviews_hash")
        ),
        sa.ForeignKeyConstraint(
            ["project_id"],
            ["projects.id"],
            ondelete="CASCADE",
            name=op.f("fk_ifc_comparison_reviews_project_id_projects"),
        ),
        sa.ForeignKeyConstraint(
            ["comparison_id"],
            ["ifc_comparisons.id"],
            ondelete="CASCADE",
            name=op.f("fk_ifc_comparison_reviews_comparison_id_ifc_comparisons"),
        ),
        sa.ForeignKeyConstraint(
            ["actor_id"], ["users.id"], name=op.f("fk_ifc_comparison_reviews_actor_id_users")
        ),
        sa.ForeignKeyConstraint(
            ["previous_review_id"],
            ["ifc_comparison_reviews.id"],
            ondelete="CASCADE",
            name=op.f("fk_ifc_comparison_reviews_previous_review_id_ifc_comparison_reviews"),
        ),
    )
    op.create_index(
        op.f("ix_ifc_comparison_reviews_project_id"), "ifc_comparison_reviews", ["project_id"]
    )
    op.create_index(
        op.f("ix_ifc_comparison_reviews_comparison_id"), "ifc_comparison_reviews", ["comparison_id"]
    )
    statements = """
        CREATE FUNCTION revision_actor_role(project uuid, actor uuid) RETURNS text
        LANGUAGE sql STABLE AS $$
            SELECT CASE WHEN m.role='admin' THEN 'admin' ELSE pm.role END
            FROM projects p JOIN memberships m ON m.organization_id=p.organization_id
            LEFT JOIN project_memberships pm ON pm.project_id=p.id AND pm.user_id=m.user_id
            WHERE p.id=project AND m.user_id=actor
        $$;
        CREATE FUNCTION protect_ifc_comparison() RETURNS trigger LANGUAGE plpgsql AS $$
        DECLARE side text; selected uuid; snapshot uuid; source jsonb; actual_role text;
                child jsonb; child_count integer; distinct_count integer;
        BEGIN
            IF TG_OP='UPDATE' THEN
                RAISE EXCEPTION 'immutable IFC comparison' USING ERRCODE='23514';
            END IF;
            IF TG_OP='DELETE' THEN
                IF EXISTS (SELECT 1 FROM projects WHERE id=OLD.project_id) THEN
                    RAISE EXCEPTION 'individual IFC comparison deletion forbidden' USING ERRCODE='23514';
                END IF;
                RETURN OLD;
            END IF;
            PERFORM 1 FROM projects WHERE id=NEW.project_id FOR UPDATE;
            actual_role := revision_actor_role(NEW.project_id,NEW.actor_id);
            IF actual_role IS NULL OR actual_role NOT IN ('admin','manager','editor')
                OR NEW.actor_role IS DISTINCT FROM actual_role
                OR NEW.actor_email IS DISTINCT FROM (SELECT email FROM users WHERE id=NEW.actor_id) THEN
                RAISE EXCEPTION 'IFC comparison actor must have current write access' USING ERRCODE='23514';
            END IF;
            IF NEW.result->>'engine_version' IS DISTINCT FROM NEW.engine_version
                OR jsonb_typeof(NEW.result::jsonb->'approval_blockers') IS DISTINCT FROM 'array' THEN
                RAISE EXCEPTION 'IFC comparison engine provenance must be coherent' USING ERRCODE='23514';
            END IF;
            FOREACH side IN ARRAY ARRAY['before','after'] LOOP
                selected := CASE side WHEN 'before' THEN NEW.before_model_version_id ELSE NEW.after_model_version_id END;
                SELECT s.id INTO snapshot FROM model_versions v JOIN design_snapshots s ON s.model_version_id=v.id
                    WHERE v.id=selected AND v.project_id=NEW.project_id AND v.source_type='ifc';
                source := NEW.result::jsonb->side;
                IF snapshot IS NULL OR (source->>'id')::uuid IS DISTINCT FROM selected
                    OR (source->>'project_id')::uuid IS DISTINCT FROM NEW.project_id
                    OR source->>'source_type' IS DISTINCT FROM 'ifc'
                    OR (source->'snapshot'->>'id')::uuid IS DISTINCT FROM snapshot
                    OR (source->'snapshot'->>'model_version_id')::uuid IS DISTINCT FROM selected
                    OR source->'snapshot'->>'content_hash' IS DISTINCT FROM (SELECT content_hash FROM design_snapshots WHERE id=snapshot)
                    OR source->>'source_hash' IS DISTINCT FROM (SELECT a.sha256 FROM assets a JOIN model_versions v ON v.asset_id=a.id WHERE v.id=selected) THEN
                    RAISE EXCEPTION 'IFC comparison sources must be coherent saved IFC versions in project' USING ERRCODE='23514';
                END IF;
                IF jsonb_typeof(source->'snapshot'->'elements') IS DISTINCT FROM 'array'
                    OR jsonb_typeof(source->'snapshot'->'quantities') IS DISTINCT FROM 'array' THEN
                    RAISE EXCEPTION 'IFC comparison requires complete frozen child references' USING ERRCODE='23514';
                END IF;
                SELECT count(*), count(DISTINCT (value->>'id')::uuid) INTO child_count, distinct_count
                    FROM jsonb_array_elements(source->'snapshot'->'elements');
                IF child_count <> (SELECT count(*) FROM elements WHERE snapshot_id=snapshot)
                    OR distinct_count <> child_count THEN
                    RAISE EXCEPTION 'IFC comparison element references must cover their selected snapshot exactly once' USING ERRCODE='23514';
                END IF;
                FOR child IN SELECT value FROM jsonb_array_elements(source->'snapshot'->'elements') LOOP
                    IF NOT EXISTS (SELECT 1 FROM elements WHERE id=(child->>'id')::uuid AND snapshot_id=snapshot) THEN
                        RAISE EXCEPTION 'IFC comparison element must belong to selected snapshot' USING ERRCODE='23514';
                    END IF;
                END LOOP;
                SELECT count(*), count(DISTINCT (value->>'id')::uuid) INTO child_count, distinct_count
                    FROM jsonb_array_elements(source->'snapshot'->'quantities');
                IF child_count <> (SELECT count(*) FROM quantities q JOIN elements e ON e.id=q.element_id WHERE e.snapshot_id=snapshot)
                    OR distinct_count <> child_count THEN
                    RAISE EXCEPTION 'IFC comparison quantity references must cover their selected snapshot exactly once' USING ERRCODE='23514';
                END IF;
                FOR child IN SELECT value FROM jsonb_array_elements(source->'snapshot'->'quantities') LOOP
                    IF NOT EXISTS (SELECT 1 FROM quantities q JOIN elements e ON e.id=q.element_id
                        WHERE q.id=(child->>'id')::uuid AND q.element_id=(child->>'element_id')::uuid
                        AND e.snapshot_id=snapshot AND e.key=child->>'element_key') THEN
                        RAISE EXCEPTION 'IFC comparison quantity must belong to its frozen element in selected snapshot' USING ERRCODE='23514';
                    END IF;
                END LOOP;
            END LOOP;
            RETURN NEW;
        END $$;
        CREATE TRIGGER immutable_ifc_comparisons BEFORE INSERT OR UPDATE OR DELETE ON ifc_comparisons
            FOR EACH ROW EXECUTE FUNCTION protect_ifc_comparison();
        CREATE FUNCTION protect_ifc_review() RETURNS trigger LANGUAGE plpgsql AS $$
        DECLARE comparison ifc_comparisons%ROWTYPE; previous ifc_comparison_reviews%ROWTYPE;
                actual_role text; expected_status text;
        BEGIN
            IF TG_OP='UPDATE' THEN
                RAISE EXCEPTION 'immutable IFC review' USING ERRCODE='23514';
            END IF;
            IF TG_OP='DELETE' THEN
                IF EXISTS (SELECT 1 FROM projects WHERE id=OLD.project_id) THEN
                    RAISE EXCEPTION 'individual IFC review deletion forbidden' USING ERRCODE='23514';
                END IF;
                RETURN OLD;
            END IF;
            PERFORM 1 FROM projects WHERE id=NEW.project_id FOR UPDATE;
            actual_role := revision_actor_role(NEW.project_id,NEW.actor_id);
            IF actual_role IS NULL OR actual_role NOT IN ('admin','manager','reviewer')
                OR NEW.actor_role IS DISTINCT FROM actual_role
                OR NEW.actor_email IS DISTINCT FROM (SELECT email FROM users WHERE id=NEW.actor_id) THEN
                RAISE EXCEPTION 'IFC review actor must have current review access' USING ERRCODE='23514';
            END IF;
            SELECT * INTO comparison FROM ifc_comparisons WHERE id=NEW.comparison_id AND project_id=NEW.project_id;
            IF comparison.id IS NULL OR NEW.comparison_hash IS DISTINCT FROM comparison.content_hash
                OR NEW.report_version IS DISTINCT FROM comparison.result->>'report_version' THEN
                RAISE EXCEPTION 'IFC review comparison must be coherent within project' USING ERRCODE='23514';
            END IF;
            SELECT * INTO previous FROM ifc_comparison_reviews WHERE comparison_id=NEW.comparison_id ORDER BY ordinal DESC LIMIT 1;
            IF NEW.ordinal <> coalesce(previous.ordinal,0)+1
                OR NEW.previous_review_id IS DISTINCT FROM previous.id
                OR NEW.previous_review_hash IS DISTINCT FROM previous.content_hash THEN
                RAISE EXCEPTION 'IFC review must append to the current review chain' USING ERRCODE='23514';
            END IF;
            expected_status := CASE NEW.decision WHEN 'approve' THEN 'approved'
                WHEN 'request_changes' THEN 'request_changes' ELSE coalesce(previous.status_after,'needs_review') END;
            IF NEW.status_after IS DISTINCT FROM expected_status THEN
                RAISE EXCEPTION 'IFC review status must follow its decisive history' USING ERRCODE='23514';
            END IF;
            IF NEW.decision='approve' AND (NOT NEW.confirm_review OR jsonb_array_length(comparison.result::jsonb->'approval_blockers')<>0) THEN
                RAISE EXCEPTION 'unresolved evidence or missing confirmation prevents approval' USING ERRCODE='23514';
            END IF;
            RETURN NEW;
        END $$;
        CREATE TRIGGER immutable_ifc_comparison_reviews BEFORE INSERT OR UPDATE OR DELETE ON ifc_comparison_reviews
            FOR EACH ROW EXECUTE FUNCTION protect_ifc_review();
    """
    # asyncpg prepares one top-level statement at a time. Dollar-quoted function
    # bodies retain their internal semicolons; split only the CREATE boundaries.
    for statement in re.split(r";\s*(?=CREATE (?:FUNCTION|TRIGGER)\b)", statements):
        op.execute(statement)


def downgrade():
    op.drop_table("ifc_comparison_reviews")
    op.execute("DROP FUNCTION protect_ifc_review()")
    op.drop_table("ifc_comparisons")
    op.execute("DROP FUNCTION protect_ifc_comparison()")
    op.execute("DROP FUNCTION revision_actor_role(uuid,uuid)")

"""p06 immutable grounded assistant interactions"""

import sqlalchemy as sa
from alembic import op

revision = "76ac6215b094"
down_revision = "617d83b253a9"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "ai_interactions",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("project_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("kind", sa.String(20), nullable=False),
        sa.Column("result", sa.JSON(), nullable=False),
        sa.Column("content_hash", sa.String(64), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_ai_interactions")),
        sa.ForeignKeyConstraint(
            ["project_id"],
            ["projects.id"],
            ondelete="CASCADE",
            name=op.f("fk_ai_interactions_project_id_projects"),
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name=op.f("fk_ai_interactions_user_id_users")
        ),
        sa.CheckConstraint("kind IN ('answer','brief')", name=op.f("ck_ai_interactions_kind")),
    )
    op.create_index(op.f("ix_ai_interactions_project_id"), "ai_interactions", ["project_id"])
    op.execute("""
        CREATE FUNCTION protect_ai_interaction() RETURNS trigger LANGUAGE plpgsql AS $$
        DECLARE
            result jsonb;
            source_kind text;
            source_id uuid;
            fact jsonb;
            citation jsonb;
            cited_id uuid;
            coherent boolean;
        BEGIN
            IF TG_OP='DELETE' THEN
                IF EXISTS (SELECT 1 FROM projects WHERE id=OLD.project_id) THEN
                    RAISE EXCEPTION 'individual AI interaction deletion forbidden' USING ERRCODE='23514';
                END IF;
                RETURN OLD;
            END IF;
            IF TG_OP='UPDATE' THEN
                RAISE EXCEPTION 'immutable AI interaction' USING ERRCODE='23514';
            END IF;
            IF NOT EXISTS (SELECT 1 FROM projects p JOIN memberships m ON m.organization_id=p.organization_id
                WHERE p.id=NEW.project_id AND m.user_id=NEW.user_id
                AND (m.role='admin' OR EXISTS (SELECT 1 FROM project_memberships pm
                    WHERE pm.project_id=p.id AND pm.user_id=NEW.user_id
                    AND pm.role IN ('manager','editor','viewer','reviewer'))))
                OR NEW.result->>'kind' IS DISTINCT FROM NEW.kind THEN
                RAISE EXCEPTION 'AI interaction actor must have project access' USING ERRCODE='23514';
            END IF;
            result := NEW.result::jsonb;
            IF jsonb_typeof(result->'claims') IS DISTINCT FROM 'array' THEN
                RAISE EXCEPTION 'AI interaction claims must be an array' USING ERRCODE='23514';
            END IF;
            IF NEW.kind='brief' THEN
                IF result->'source' IS DISTINCT FROM 'null'::jsonb
                    OR result->'evidence' IS DISTINCT FROM 'null'::jsonb
                    OR jsonb_array_length(result->'claims')<>0 THEN
                    RAISE EXCEPTION 'AI brief cannot include domain evidence references' USING ERRCODE='23514';
                END IF;
                RETURN NEW;
            END IF;
            source_kind := result->'source'->>'kind';
            IF source_kind IS NULL OR source_kind NOT IN ('project','model','estimate','schedule','scenario')
                OR NOT (result->'source' ? 'id')
                OR result->'source' IS DISTINCT FROM result->'evidence'->'source'
                OR jsonb_typeof(result->'evidence'->'facts') IS DISTINCT FROM 'array' THEN
                RAISE EXCEPTION 'AI answer requires coherent explicit evidence source' USING ERRCODE='23514';
            END IF;
            source_id := (result->'source'->>'id')::uuid;
            coherent := CASE source_kind
                WHEN 'project' THEN source_id IS NULL
                WHEN 'model' THEN EXISTS (SELECT 1 FROM model_versions WHERE id=source_id AND project_id=NEW.project_id)
                WHEN 'estimate' THEN EXISTS (SELECT 1 FROM estimate_versions WHERE id=source_id AND project_id=NEW.project_id)
                WHEN 'schedule' THEN EXISTS (SELECT 1 FROM schedule_runs WHERE id=source_id AND project_id=NEW.project_id)
                WHEN 'scenario' THEN EXISTS (SELECT 1 FROM scenario_runs WHERE id=source_id AND project_id=NEW.project_id)
                ELSE false END;
            IF NOT coherent THEN
                RAISE EXCEPTION 'AI source must belong to project' USING ERRCODE='23514';
            END IF;
            FOR fact IN SELECT value FROM jsonb_array_elements(result->'claims') LOOP
                IF NOT (result->'evidence'->'facts' @> jsonb_build_array(fact)) THEN
                    RAISE EXCEPTION 'AI claims must use retained evidence facts' USING ERRCODE='23514';
                END IF;
            END LOOP;
            FOR fact IN SELECT value FROM jsonb_array_elements(result->'evidence'->'facts') LOOP
                citation := fact->'citation';
                cited_id := (citation->>'id')::uuid;
                coherent := CASE source_kind
                    WHEN 'project' THEN citation->>'kind'='project' AND cited_id=NEW.project_id
                    WHEN 'model' THEN (citation->>'kind'='model' AND cited_id=source_id)
                        OR (citation->>'kind'='quantity' AND EXISTS (SELECT 1 FROM quantities q
                            JOIN elements e ON e.id=q.element_id JOIN design_snapshots s ON s.id=e.snapshot_id
                            WHERE q.id=cited_id AND s.model_version_id=source_id))
                    WHEN 'estimate' THEN (citation->>'kind'='estimate' AND cited_id=source_id)
                        OR (citation->>'kind'='estimate_line' AND EXISTS (SELECT 1 FROM estimate_lines
                            WHERE id=cited_id AND estimate_id=source_id))
                    WHEN 'schedule' THEN (citation->>'kind'='schedule' AND cited_id=source_id)
                        OR (citation->>'kind'='schedule_activity' AND EXISTS (SELECT 1 FROM schedule_lines
                            WHERE activity_id=cited_id AND run_id=source_id))
                    WHEN 'scenario' THEN citation->>'kind'='scenario' AND cited_id=source_id
                    ELSE false END;
                IF coherent IS DISTINCT FROM true THEN
                    RAISE EXCEPTION 'AI citation must belong to selected source' USING ERRCODE='23514';
                END IF;
            END LOOP;
            RETURN NEW;
        END $$;
    """)
    op.execute(
        "CREATE TRIGGER immutable_ai_interactions BEFORE INSERT OR UPDATE OR DELETE ON ai_interactions FOR EACH ROW EXECUTE FUNCTION protect_ai_interaction()"
    )


def downgrade():
    op.drop_table("ai_interactions")
    op.execute("DROP FUNCTION protect_ai_interaction()")

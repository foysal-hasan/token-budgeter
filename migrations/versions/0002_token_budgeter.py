"""Token budgeter: usage logs as totals, and prices an organization added."""

from alembic import op

revision = "token_budgeter_01"
down_revision = "0001"

TABLES = ("token_budgeter_logs", "token_budgeter_prices")


def upgrade() -> None:
    op.execute("""
    CREATE TABLE token_budgeter_logs (
        id uuid PRIMARY KEY DEFAULT uuidv7(),
        org_id uuid NOT NULL REFERENCES organizations ON DELETE CASCADE,
        name text NOT NULL,
        status text NOT NULL DEFAULT 'reading' CHECK (status IN ('reading', 'ready', 'failed')),
        upload text,
        error text,
        analysis jsonb,
        calls int,
        known_cost numeric,
        advice_status text NOT NULL DEFAULT 'none' CHECK (advice_status IN ('none', 'working', 'ready', 'failed')),
        advice_run int NOT NULL DEFAULT 0,
        advice jsonb,
        advice_error text,
        advice_by text,
        created_by text NOT NULL,
        created_at timestamptz NOT NULL DEFAULT now()
    );
    CREATE INDEX ON token_budgeter_logs (org_id, id DESC);
    CREATE TABLE token_budgeter_prices (
        org_id uuid NOT NULL REFERENCES organizations ON DELETE CASCADE,
        model text NOT NULL,
        price jsonb NOT NULL,
        revision int NOT NULL DEFAULT 1,
        changed_by text NOT NULL,
        changed_at timestamptz NOT NULL DEFAULT now(),
        PRIMARY KEY (org_id, model)
    );
    """)
    for table in TABLES:
        op.execute(f"""
        ALTER TABLE {table} ENABLE ROW LEVEL SECURITY;
        CREATE POLICY own_organization ON {table} TO app
            USING (org_id = nullif(current_setting('app.org_id', true), '')::uuid)
            WITH CHECK (org_id = nullif(current_setting('app.org_id', true), '')::uuid);
        """)


def downgrade() -> None:
    op.execute(f"DROP TABLE {', '.join(TABLES)}")

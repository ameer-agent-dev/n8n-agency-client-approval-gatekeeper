-- =============================================================================
-- Project 08: Agency Client Feedback SLA, Revision-Cap Enforcement &
--             Automated Queue-Pause / Change-Order Gatekeeper
-- Schema:     proj08_agency (isolated inside shared n8n_portfolio database)
-- Monetary:   100% NUMERIC(12,2) — ZERO FLOAT / REAL / DOUBLE PRECISION columns
-- =============================================================================

CREATE SCHEMA IF NOT EXISTS proj08_agency;

-- 1. Agency Projects & Rate Card Registry (single designated approver + hard cap)
CREATE TABLE IF NOT EXISTS proj08_agency.projects (
    id                 BIGSERIAL PRIMARY KEY,
    project_code       TEXT NOT NULL UNIQUE,
    client_name        TEXT NOT NULL,
    project_name       TEXT NOT NULL,
    approver_name      TEXT NOT NULL,
    approver_email     TEXT NOT NULL,
    pm_email           TEXT NOT NULL,
    account_lead_email TEXT NOT NULL,
    max_rounds         INTEGER NOT NULL DEFAULT 2 CHECK (max_rounds >= 0),
    hourly_rate        NUMERIC(12,2) NOT NULL DEFAULT 175.00 CHECK (hourly_rate >= 0),
    overage_flat_fee   NUMERIC(12,2) NOT NULL DEFAULT 850.00 CHECK (overage_flat_fee >= 0),
    contract_budget    NUMERIC(12,2) NOT NULL DEFAULT 18500.00 CHECK (contract_budget >= 0),
    sla_hours          INTEGER NOT NULL DEFAULT 72 CHECK (sla_hours > 0),
    status             TEXT NOT NULL DEFAULT 'ACTIVE',
    created_at         TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at         TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- 2. Deliverable Milestones (locked single approver, live revision counter, status machine)
CREATE TABLE IF NOT EXISTS proj08_agency.deliverable_milestones (
    id                     BIGSERIAL PRIMARY KEY,
    milestone_code         TEXT NOT NULL UNIQUE,
    project_id             BIGINT NOT NULL REFERENCES proj08_agency.projects(id) ON DELETE CASCADE,
    project_code           TEXT NOT NULL,
    title                  TEXT NOT NULL,
    deliverable_url        TEXT NOT NULL,
    approver_email         TEXT NOT NULL,
    max_rounds             INTEGER NOT NULL DEFAULT 2 CHECK (max_rounds >= 0),
    revision_count         INTEGER NOT NULL DEFAULT 0 CHECK (revision_count >= 0),
    feedback_token         TEXT NOT NULL UNIQUE,
    status                 TEXT NOT NULL DEFAULT 'AWAITING_CLIENT_FEEDBACK',
    approval_pdf_minio_key TEXT,
    approved_at            TIMESTAMPTZ,
    approved_by            TEXT,
    submitted_by           TEXT NOT NULL DEFAULT 'pm@agency.local',
    metadata               JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at             TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at             TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_p08_milestones_project_code
    ON proj08_agency.deliverable_milestones (project_code);
CREATE INDEX IF NOT EXISTS idx_p08_milestones_status
    ON proj08_agency.deliverable_milestones (status);

-- 3. Revision Cycles Audit Log (every feedback submission, including blocked unauthorized attempts)
CREATE TABLE IF NOT EXISTS proj08_agency.revision_cycles (
    id                     BIGSERIAL PRIMARY KEY,
    milestone_id           BIGINT NOT NULL REFERENCES proj08_agency.deliverable_milestones(id) ON DELETE CASCADE,
    milestone_code         TEXT NOT NULL,
    round_number           INTEGER NOT NULL DEFAULT 0,
    submitter_email        TEXT NOT NULL,
    is_authorized_approver BOOLEAN NOT NULL,
    decision               TEXT NOT NULL,
    feedback_summary       TEXT NOT NULL DEFAULT '',
    action_taken           TEXT NOT NULL,
    change_order_code      TEXT,
    metadata               JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at             TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_p08_revision_cycles_milestone
    ON proj08_agency.revision_cycles (milestone_code, created_at DESC);

-- 4. SLA Countdown Timers (24h reminder -> 48h warning -> 72h breach + Account Lead HITL)
CREATE TABLE IF NOT EXISTS proj08_agency.sla_timers (
    id                   BIGSERIAL PRIMARY KEY,
    milestone_id         BIGINT NOT NULL UNIQUE REFERENCES proj08_agency.deliverable_milestones(id) ON DELETE CASCADE,
    milestone_code       TEXT NOT NULL,
    approver_email       TEXT NOT NULL,
    account_lead_email   TEXT NOT NULL,
    started_at           TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    reminder_24h_at      TIMESTAMPTZ NOT NULL,
    warning_48h_at       TIMESTAMPTZ NOT NULL,
    breach_72h_at        TIMESTAMPTZ NOT NULL,
    reminder_24h_sent_at TIMESTAMPTZ,
    warning_48h_sent_at  TIMESTAMPTZ,
    breach_72h_sent_at   TIMESTAMPTZ,
    escalation_stage     TEXT NOT NULL DEFAULT 'ACTIVE',
    hitl_decision        TEXT,
    hitl_decided_by      TEXT,
    hitl_decided_at      TIMESTAMPTZ,
    sla_status           TEXT NOT NULL DEFAULT 'RUNNING',
    test_mode_seconds    INTEGER,
    metadata             JSONB NOT NULL DEFAULT '{}'::jsonb,
    updated_at           TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_p08_sla_timers_status_breach
    ON proj08_agency.sla_timers (sla_status, breach_72h_at);

-- 5. Formal Change Orders (penny-exact NUMERIC(12,2) rate-card calculation + PDF archival + e-acceptance)
CREATE TABLE IF NOT EXISTS proj08_agency.change_orders (
    id                       BIGSERIAL PRIMARY KEY,
    co_code                  TEXT NOT NULL UNIQUE,
    milestone_id             BIGINT NOT NULL REFERENCES proj08_agency.deliverable_milestones(id) ON DELETE CASCADE,
    milestone_code           TEXT NOT NULL,
    project_id               BIGINT NOT NULL REFERENCES proj08_agency.projects(id) ON DELETE CASCADE,
    project_code             TEXT NOT NULL,
    revision_round_requested INTEGER NOT NULL,
    included_max_rounds      INTEGER NOT NULL,
    hourly_rate              NUMERIC(12,2) NOT NULL CHECK (hourly_rate >= 0),
    base_overage_fee         NUMERIC(12,2) NOT NULL CHECK (base_overage_fee >= 0),
    extra_hours              NUMERIC(12,2) NOT NULL DEFAULT 0.00 CHECK (extra_hours >= 0),
    overage_fee              NUMERIC(12,2) NOT NULL CHECK (overage_fee >= 0),
    currency                 TEXT NOT NULL DEFAULT 'USD',
    scope_notes              TEXT NOT NULL DEFAULT '',
    approver_email           TEXT NOT NULL,
    pm_email                 TEXT NOT NULL,
    acceptance_token         TEXT NOT NULL UNIQUE,
    pdf_minio_key            TEXT,
    client_email_sent        BOOLEAN NOT NULL DEFAULT FALSE,
    pm_signed_off            BOOLEAN NOT NULL DEFAULT FALSE,
    pm_signed_by             TEXT,
    pm_signed_at             TIMESTAMPTZ,
    pm_notes                 TEXT,
    accepted_by_email        TEXT,
    accepted_by_name         TEXT,
    accepted_at              TIMESTAMPTZ,
    status                   TEXT NOT NULL DEFAULT 'ISSUED_AWAITING_ACCEPTANCE',
    metadata                 JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at               TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at               TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_p08_change_orders_milestone
    ON proj08_agency.change_orders (milestone_code, status);

-- 6. Workflow-Level Error Trigger Audit Table
CREATE TABLE IF NOT EXISTS proj08_agency.workflow_errors (
    id                  BIGSERIAL PRIMARY KEY,
    error_code          TEXT NOT NULL UNIQUE,
    failed_workflow_id  TEXT,
    failed_workflow_name TEXT,
    failed_execution_id TEXT,
    failed_node         TEXT,
    error_message       TEXT NOT NULL,
    metadata            JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

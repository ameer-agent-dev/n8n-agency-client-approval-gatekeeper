-- =============================================================================
-- Project 08: Idempotent Seed Data for Agency SLA & Revision Gatekeeper
-- Rate card: $175.00/hr | Base overage Change Order fee: $850.00 | Max rounds: 2
-- =============================================================================

INSERT INTO proj08_agency.projects (
    project_code,
    client_name,
    project_name,
    approver_name,
    approver_email,
    pm_email,
    account_lead_email,
    max_rounds,
    hourly_rate,
    overage_flat_fee,
    contract_budget,
    sla_hours,
    status
) VALUES
(
    'PRJ-ACME-2026',
    'Acme Robotics Inc.',
    '2026 Brand & Web Platform Redesign',
    'Elena Vance (VP Marketing)',
    'elena.approver@client.local',
    'pm.lead@agency.local',
    'account.director@agency.local',
    2,
    175.00,
    850.00,
    24000.00,
    72,
    'ACTIVE'
),
(
    'PRJ-NOVA-2026',
    'Nova Health Systems',
    'Patient Portal UX Sprint',
    'Marcus Chen (Head of Product)',
    'marcus.approver@nova.local',
    'pm.lead@agency.local',
    'account.director@agency.local',
    2,
    175.00,
    850.00,
    18500.00,
    72,
    'ACTIVE'
)
ON CONFLICT (project_code) DO UPDATE SET
    client_name        = EXCLUDED.client_name,
    project_name       = EXCLUDED.project_name,
    approver_name      = EXCLUDED.approver_name,
    approver_email     = EXCLUDED.approver_email,
    pm_email           = EXCLUDED.pm_email,
    account_lead_email = EXCLUDED.account_lead_email,
    max_rounds         = EXCLUDED.max_rounds,
    hourly_rate        = EXCLUDED.hourly_rate,
    overage_flat_fee   = EXCLUDED.overage_flat_fee,
    contract_budget    = EXCLUDED.contract_budget,
    sla_hours          = EXCLUDED.sla_hours,
    status             = EXCLUDED.status,
    updated_at         = NOW();

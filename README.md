<div align="center">

# n8n Agency Client Approval Gatekeeper

**Self-hosted agency operations workflow that enforces a single authorized client approver, tracks 72-hour feedback SLAs, caps revision rounds, and generates Change Order PDFs.**

[![n8n](https://img.shields.io/badge/n8n-2.49.6-EA4B71?style=for-the-badge&logo=n8n&logoColor=white)](https://n8n.io/)
[![PostgreSQL](https://img.shields.io/badge/PostgreSQL-16.8-4169E1?style=for-the-badge&logo=postgresql&logoColor=white)](https://www.postgresql.org/)
[![Gotenberg](https://img.shields.io/badge/Gotenberg-8.17.3-0EA5E9?style=for-the-badge)](https://gotenberg.dev/)
[![MinIO](https://img.shields.io/badge/MinIO-Artifacts-C72E49?style=for-the-badge&logo=minio&logoColor=white)](https://min.io/)
[![Self-Hosted](https://img.shields.io/badge/$0%2Fmo-Self--Hosted-16A34A?style=for-the-badge)](docker-compose.yml)
[![MIT License](https://img.shields.io/badge/License-MIT-0F172A?style=for-the-badge)](LICENSE)

</div>

## The Problem It Solves

Creative and dev agencies lose huge chunks of project margin to three familiar headaches: clients going silent for two weeks on feedback, random junior stakeholders emailing conflicting edits, and "just one more quick tweak" turning two included revision rounds into six unpaid ones. Agency founders vent about these exact failure modes in [r/agency: Anyone else deal with slow client feedback?](https://www.reddit.com/r/agency/comments/1rko6rg/anyone_else_deal_with_slow_client_feedback_and/) and [r/agency: What's the worst way you've ever lost a client?](https://www.reddit.com/r/agency/comments/1nbo65x/whats_the_worst_way_youve_ever_lost_a_client/).

This n8n workflow turns contract terms into calm, automatic guardrails. Every deliverable milestone locks in a single authorized approver email, runs a 24h/48h/72h feedback SLA timer with a queue-pause option, blocks unauthorized feedback with a polite alert, generates a formal Gotenberg Change Order PDF the moment included revision rounds are exceeded, and issues a timestamped Approval Receipt PDF on final sign-off.

## How It Works

```mermaid
flowchart TD
    A["PM Submits Deliverable Milestone"] --> B["Register Locked Approver, Revision Cap, and 72h SLA Timer"]
    B --> C["Email Tokenized Review Link to Authorized Approver"]
    B --> D["Hourly SLA Monitor (24h Reminder -> 48h Warning -> 72h Breach)"]
    D -->|"72h Breach"| E["Account Lead Decides: Send Queue-Pause Notice or Extend"]
    C --> F{"Client Feedback Submission"}
    F -->|"Unauthorized Email"| G["Reject with HTTP 403 and Alert PM"]
    F -->|"Approved"| H["Render Gotenberg Approval Receipt PDF and Archive"]
    F -->|"Revision Within Cap"| I["Increment Counter and Notify Production Team"]
    F -->|"Revision Over Cap"| J["Place Hold, Calculate Overage Fee, and Generate Change Order PDF"]
    J --> K["PM Sign-Off + Client E-Acceptance Clears Hold"]
```

- **Single-approver enforcement:** Rejects feedback submitted by anyone other than the contracted primary approver email (HTTP 403) so side-channel requests never mutate project scope or burn revision counts.
- **24h / 48h / 72h feedback SLA monitor:** Sends automatic reminders at 24h and 48h, then asks the Account Lead at 72h whether to pause sprint capacity (`QUEUED_PAUSED`) until feedback arrives.
- **Automatic Change Order PDFs:** When a client requests a revision beyond the included cap, calculates the exact `NUMERIC(12,2)` overage fee from your PostgreSQL rate card, places the milestone on hold, renders a PDF via Gotenberg, and unlocks work after PM sign-off and tokenized client e-acceptance.
- **Timestamped approval receipts:** Formal approvals immediately generate and archive a signed Approval Receipt PDF in MinIO and email copies to both client and PM.

## Zero-Cost Stack ($0/month)

| Component | Tool / Image | Role |
| :--- | :--- | :--- |
| Workflow Engine | `docker.n8n.io/n8nio/n8n:2.49.6` | Orchestrates milestones, SLA sweeps, forms, and Change Orders |
| Contract Ledger | `postgres:16.8-alpine` | Tracks rate cards, single approvers, revision rounds, and SLA timers |
| PDF Generator | `gotenberg/gotenberg:8.17.3` | Renders Change Order and Approval Receipt PDFs from HTML |
| Artifact Archive | `coollabsio/minio:RELEASE.2025-10-15T17-29-55Z` + `minio/mc` | Permanently archives signed PDFs in `agency-artifacts` |
| Email & Alerts | `axllent/mailpit:v1.33.1` + `./mock-sink` | Local SMTP delivery inspection and internal Slack/Discord webhook mock |

## Quickstart (5 Minutes on Localhost)

```bash
git clone https://github.com/ameer-agent-dev/n8n-agency-client-approval-gatekeeper.git
cd n8n-agency-client-approval-gatekeeper
cp .env.example .env
docker compose up -d --build
```

Open `http://localhost:5678`, create a Personal API Key (`Settings -> n8n API`), set `N8N_API_KEY` in `.env`, and import all four linked workflows:

```bash
python3 scripts/import_and_link.py
```

Bind your `Postgres`, `MinIO S3`, and `SMTP` credentials in n8n and register a milestone via `POST http://localhost:5678/webhook/p08/submit-milestone` or the built-in n8n Form.

## Included Workflows & Client Deployment

| Workflow File | Display Name | Trigger | Purpose |
| :--- | :--- | :--- | :--- |
| [`00_parent_agency_milestone_gatekeeper.json`](workflows/00_parent_agency_milestone_gatekeeper.json) | `[Agency Approval Gate] 1. Milestone Gatekeeper` | Webhook / n8n Form | Registers milestones, starts SLA timers, and emails client review links |
| [`01_sub_sla_countdown_queue_pause.json`](workflows/01_sub_sla_countdown_queue_pause.json) | `[Agency Approval Gate] 2. Feedback SLA & Queue-Pause Monitor` | Schedule / Sub-workflow / Webhook / Form | Sweeps 24h/48h/72h timers and processes queue-pause decisions |
| [`02_sub_single_approver_revision_router.json`](workflows/02_sub_single_approver_revision_router.json) | `[Agency Approval Gate] 3. Single-Approver Revision Router` | Webhook / n8n Form | Enforces single approver, issues Approval PDFs, and routes overages |
| [`03_sub_change_order_generator.json`](workflows/03_sub_change_order_generator.json) | `[Agency Approval Gate] 4. Change Order PDF & Sign-Off` | Sub-workflow / Webhooks / Form / Error Trigger | Generates Change Order PDFs and handles PM + client e-acceptance |

To deploy for an agency on a VPS or n8n Cloud, set `N8N_BASE_URL` to your custom client-portal domain (for example `https://approvals.youragency.com`), attach your workspace SMTP account, and load your client rate cards into `proj08_agency.client_projects`.

## Testing & License

End-to-end automated tests are in [`tests/run_tests.py`](tests/run_tests.py), with verified results in [`tests/TEST_REPORT.md`](tests/TEST_REPORT.md). Released under the [MIT License](LICENSE).

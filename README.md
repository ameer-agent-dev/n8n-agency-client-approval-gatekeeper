<p align="center">
  <img src="https://img.shields.io/badge/n8n-2.49.6_CE-EA4B71?style=for-the-badge&logo=n8n&logoColor=white" alt="n8n" />
  <img src="https://img.shields.io/badge/PostgreSQL-16.8-4169E1?style=for-the-badge&logo=postgresql&logoColor=white" alt="PostgreSQL" />
  <img src="https://img.shields.io/badge/Gotenberg-8.17.3_PDF-00ADD8?style=for-the-badge&logo=adobeacrobatreader&logoColor=white" alt="Gotenberg" />
  <img src="https://img.shields.io/badge/MinIO-S3_Archive-C72E49?style=for-the-badge&logo=minio&logoColor=white" alt="MinIO" />
  <img src="https://img.shields.io/badge/Mailpit-SMTP%20%2F%20UI-22C55E?style=for-the-badge&logo=maildotru&logoColor=white" alt="Mailpit" />
  <img src="https://img.shields.io/badge/Discord%20%2F%20Webhooks-HITL-5865F2?style=for-the-badge&logo=discord&logoColor=white" alt="Webhooks" />
  <img src="https://img.shields.io/badge/Docker-Pinned_Tags-2496ED?style=for-the-badge&logo=docker&logoColor=white" alt="Docker" />
  <img src="https://img.shields.io/badge/Stack_Cost-%240%2Fmonth-10B981?style=for-the-badge" alt="$0/month" />
  <img src="https://img.shields.io/badge/AI%20%2F%20LLM-0%25_Deterministic-0F172A?style=for-the-badge" alt="100% Deterministic" />
</p>

# Agency Client Feedback SLA, Revision-Cap Enforcement & Automated Queue-Pause / Change-Order Gatekeeper

A **100% deterministic, `$0/month` open-source** nested n8n governance system for creative, web, and software agencies. It eliminates margin-destroying committee feedback, stalled client reviews, and unbilled extra revision rounds by enforcing **single-approver locks**, **24h / 48h / 72h feedback SLA countdowns with Account Lead queue-pause HITL**, **hard revision-round caps**, and **automated Gotenberg Change Order & Approval Receipt PDFs archived in MinIO S3**.

---

## 1. Real-World Problem & 2025–2026 Evidence

Agency owners repeatedly cite two operational failures that silently wipe out project margins and cause client churn:

- **Slow committee feedback & stalled delivery schedules:** Agency founders on `r/agency` reported that unmonitored client review delays blow up studio scheduling unless agencies enforce a **single designated approver**, **48–72h feedback SLAs**, structured feedback forms, and automated queue-pause notices ([r/agency — "Anyone else deal with slow client feedback..."](https://www.reddit.com/r/agency/comments/1rko6rg/anyone_else_deal_with_slow_client_feedback_and/)).
- **Scope creep & unbilled revision cycles:** In post-mortems of lost retainers and margin collapse ([r/agency — "What's the worst way you've ever lost a client?"](https://www.reddit.com/r/agency/comments/1nbo65x/whats_the_worst_way_youve_ever_lost_a_client/)), agencies point to missing hard revision caps, ad-hoc stakeholder emails bypassing the primary approver, and verbal approvals lacking timestamped sign-off receipts.

### Gap vs. Existing `n8n.io/workflows` Templates
Existing agency templates such as **`n8n.io/workflows` #8122** rely on **paid Typeform + paid OpenAI + paid Slack** and stop at basic client onboarding folder creation. **Zero free templates** on `n8n.io/workflows` enforce:
1. Database-locked **single-approver HTTP `403` rejection** with primary-contact alerting,
2. Stateful **24h -> 48h -> 72h SLA countdown sweeps** with Account Lead HITL queue-pause / deemed-approved controls,
3. Hard **revision-round caps** backed by exact `NUMERIC(12,2)` rate-card Change Order calculations, and
4. Automated **Gotenberg PDF rendering** (Change Orders & timestamped Approval Receipts) archived to **MinIO S3** and dispatched via **SMTP** with tokenized e-acceptance — all at `$0/month` and zero LLM dependency.

---

## 2. System Architecture

### 2.1 Four Nested Workflows (`workflows/`)

```mermaid
flowchart TD
    PM["PM / Internal Form\n/form/p08/submit-milestone-form\nPOST /webhook/p08/submit-milestone"] --> P0["00 Parent: Agency Milestone Gatekeeper"]
    P0 -->|"Register milestone + locked approver + SLA timer"| PG[("PostgreSQL 16\nproj08_agency")]
    P0 -->|"Execute Workflow (Sub-WF 1)"| S1["01 Sub-WF: SLA Countdown & Queue Pause\nSchedule (15m) + /webhook/p08/sla-sweep\n/webhook/p08/sla-decision + Form"]
    P0 -->|"Tokenized Feedback Link"| SMTP["Mailpit SMTP / UI"]

    CL["Client Feedback\n/form/p08/client-feedback-form\nPOST /webhook/p08/client-feedback"] --> S2["02 Sub-WF: Single-Approver Revision Router"]
    S2 -->|"Email != approver_email"| R403["HTTP 403 Rejected\nAlert Locked Approver\nCounter Unchanged"]
    S2 -->|"Approved"| APP["Gotenberg Approval Receipt PDF\n-> MinIO agency-artifacts\n-> Mailpit SMTP"]
    S2 -->|"Changes Requested\nrevision_count < max_rounds"| REV["Increment Counter (0->1->2)\nNotify PM & Ops Sink"]
    S2 -->|"Changes Requested\nrevision_count >= max_rounds"| S3["03 Sub-WF: Change Order Generator\n+ Error Trigger Owner"]

    S3 -->|"NUMERIC(12,2) Rate Card Math\nPlace HOLD_AWAITING_CO"| GOT["Gotenberg PDF Renderer"]
    GOT --> MINIO[("MinIO S3\nagency-artifacts")]
    MINIO -->|"Merge Binary + Metadata"| SMTP
    S3 -->|"POST /webhook/p08/pm-co-signoff"| PMCO["PM HITL Countersignature"]
    S3 -->|"POST /webhook/p08/accept-co\n/form/p08/accept-co-form"| ACC["Client Tokenized E-Acceptance\nClears Hold -> IN_PROGRESS_CO_APPROVED"]

    S1 -->|"24h -> 48h -> 72h Breach"| HITL["Account Lead HITL\nQueue-Pause / Deemed Approved / Extend 24h"]
    HITL --> SINK["Discord / Mock Sink\n/webhook/p08"]
    ERR["Unhandled Error Trigger"] -.->|"Logs to workflow_errors"| S3
```

### 2.2 Deliverable Milestone State Machine

```mermaid
stateDiagram-v2
    [*] --> AWAITING_CLIENT_FEEDBACK : PM submits milestone (SLA timer RUNNING)

    AWAITING_CLIENT_FEEDBACK --> AWAITING_CLIENT_FEEDBACK : Unauthorized email (HTTP 403 blocked)
    AWAITING_CLIENT_FEEDBACK --> IN_REVISION : Approver Changes Requested (round < max_rounds)
    IN_REVISION --> IN_REVISION : Approver Changes Requested (round < max_rounds)
    IN_REVISION --> HOLD_AWAITING_CO : Approver Changes Requested (round >= max_rounds -> Sub-WF 3 CO PDF)
    AWAITING_CLIENT_FEEDBACK --> HOLD_AWAITING_CO : Overage revision requested (max_rounds = 0)

    HOLD_AWAITING_CO --> IN_PROGRESS_CO_APPROVED : Client e-accepts Change Order (valid token + approver)
    IN_PROGRESS_CO_APPROVED --> APPROVED : Approver submits Approved (Gotenberg Receipt PDF)
    IN_REVISION --> APPROVED : Approver submits Approved (Gotenberg Receipt PDF)
    AWAITING_CLIENT_FEEDBACK --> APPROVED : Approver submits Approved (Gotenberg Receipt PDF)

    AWAITING_CLIENT_FEEDBACK --> QUEUED_PAUSED : 72h SLA breach + Account Lead Send Queue-Pause Notice
    AWAITING_CLIENT_FEEDBACK --> DEEMED_APPROVED : 72h SLA breach + Account Lead Mark Deemed Approved

    APPROVED --> [*]
    DEEMED_APPROVED --> [*]
```

---

## 3. `$0/month` Bill of Materials (Zero Paid SaaS / Zero LLMs)

| Component | Open-Source Tool / Pinned Image | Role in Project 08 | Monthly Cost |
| :--- | :--- | :--- | :---: |
| **Workflow Engine** | `docker.n8n.io/n8nio/n8n:2.49.6` | Parent + 3 Sub-Workflows, Native Forms, Webhooks, Error Trigger | `$0` |
| **State & Rate Card DB** | `postgres:16.8-alpine` | `proj08_agency` schema (`NUMERIC(12,2)` rate cards, timers, audit logs) | `$0` |
| **PDF Renderer** | `gotenberg/gotenberg:8.17.3` | Deterministic HTML-to-PDF rendering for Change Orders & Approval Receipts | `$0` |
| **Artifact Object Store** | `coollabsio/minio:RELEASE.2025-10-15T17-29-55Z` | Permanent S3 archival in `agency-artifacts` bucket | `$0` |
| **Email Transport & UI** | `axllent/mailpit:v1.33.1` | Local SMTP delivery + attachment inspection API (`http://localhost:8025`) | `$0` |
| **Ops / HITL Alerts** | Discord Webhooks / Local Mock Sink (`:8091`) | Real-time agency channel notifications (`/webhook/p08`) | `$0` |
| **AI / LLM** | **None (100% Deterministic)** | Zero prompt drift, zero token spend, instant auditable math | `$0` |
| **Total** | | | **`$0/month`** |

---

## 4. 5-Minute Localhost Quickstart

### Option A: Shared Portfolio Infrastructure (Recommended)
1. Ensure the shared Stage 0 infrastructure is running (`../shared-infra/docker-compose.yml` on external network `n8n_shared_infra`).
2. Initialize the isolated `proj08_agency` schema and seeded rate-card projects (`$175.00/hr`, `$850.00` base overage fee, `max_rounds = 2`):
   ```bash
   docker exec -i shared-postgres psql -U n8n_admin -d n8n_portfolio < sql/schema.sql
   docker exec -i shared-postgres psql -U n8n_admin -d n8n_portfolio < sql/seed_test_data.sql
   ```
3. Import and activate the 4 JSON files in `workflows/` in order (`03` -> `01` -> `02` -> `00`), binding the shared Postgres, MinIO S3, and Mailpit SMTP credentials.
4. Run the automated end-to-end test suite (100% Python stdlib, zero pip installs):
   ```bash
   python tests/run_tests.py
   ```

### Option B: Standalone Stack (`--profile standalone`)
```bash
cp .env.example .env
docker network create n8n_shared_infra || true
docker compose --profile standalone up -d
```

### Live Webhook & Native Form Endpoints
| Endpoint | Workflow | Purpose |
| :--- | :--- | :--- |
| `POST /webhook/p08/submit-milestone` | `00` Parent | Register milestone, lock single approver & cap, start SLA timer, email feedback token |
| `GET /form/p08/submit-milestone-form` | `00` Parent | Native n8n Form for PM milestone submission |
| `POST /webhook/p08/sla-sweep` | `01` Sub-WF 1 | On-demand 24h -> 48h -> 72h SLA sweep (also runs every 15m via Schedule Trigger) |
| `POST /webhook/p08/sla-decision` | `01` Sub-WF 1 | Account Lead HITL decision (`Send Queue-Pause Notice` / `Mark Deemed Approved` / `Extend 24h`) |
| `GET /form/p08/sla-decision-form` | `01` Sub-WF 1 | Native n8n Form for Account Lead SLA breach decisions |
| `POST /webhook/p08/client-feedback` | `02` Sub-WF 2 | Single-approver guard (403 on unauthorized), revision counter, Approval Receipt PDF, CO trigger |
| `GET /form/p08/client-feedback-form` | `02` Sub-WF 2 | Structured tokenized client feedback form |
| `POST /webhook/p08/pm-co-signoff` | `03` Sub-WF 3 | PM HITL countersignature (`approve_co` / `cancel_co`) for issued Change Orders |
| `POST /webhook/p08/accept-co` | `03` Sub-WF 3 | Tokenized client e-acceptance clearing `HOLD_AWAITING_CO` -> `IN_PROGRESS_CO_APPROVED` |
| `GET /form/p08/accept-co-form` | `03` Sub-WF 3 | Native n8n Form for client Change Order e-acceptance |

---

## 5. Verified Test Matrix

Full live execution proof—including real n8n execution IDs, HTTP status codes, PostgreSQL row transitions, MinIO PDF archive keys, and Mailpit attachment sizes—is recorded automatically in [`tests/TEST_REPORT.md`](tests/TEST_REPORT.md).

| ID | End-to-End Scenario | Expected Outcome | Verification |
| :---: | :--- | :--- | :---: |
| **`S1`** | Milestone Submission + Unauthorized Colleague Feedback | Tokenized Mailpit email + SLA timer created; unauthorized email rejected with HTTP `403`, counter unchanged (`0/2`), primary approver alerted | See [`tests/TEST_REPORT.md`](tests/TEST_REPORT.md) |
| **`S2`** | Designated Approver Revisions 1 of 2 & 2 of 2 | Both requests return HTTP `200` (`REVISION_ACCEPTED`); Postgres counter increments `0 -> 1 -> 2` cleanly | See [`tests/TEST_REPORT.md`](tests/TEST_REPORT.md) |
| **`S3`** | Revision 3 of 2 -> Sub-WF 3 Change Order PDF + PM Sign-Off | Computes exact `$850.00` (`$175.00/hr` rate card), renders Gotenberg PDF -> MinIO `agency-artifacts` + Mailpit SMTP attachment, sets `HOLD_AWAITING_CO`, records PM HITL sign-off | See [`tests/TEST_REPORT.md`](tests/TEST_REPORT.md) |
| **`S4`** | Client E-Acceptance + Final Approval Receipt PDF | Rejects unauthorized CO signer (`403`); designated signer clears hold -> `IN_PROGRESS_CO_APPROVED`; final `Approved` archives Gotenberg Approval Receipt PDF in MinIO + Mailpit | See [`tests/TEST_REPORT.md`](tests/TEST_REPORT.md) |
| **`S5`** | Fast-Mode SLA Timeout (24h -> 48h -> 72h) + Queue-Pause HITL | Sweeps all 3 thresholds (`REMINDER_24H` -> `WARNING_48H` -> `BREACH_72H_PENDING_HITL`), emails Account Lead, HITL `Send Queue-Pause Notice` sets `QUEUED_PAUSED` | See [`tests/TEST_REPORT.md`](tests/TEST_REPORT.md) |
| **`S6`** | Validation 400 + Idempotent Replay + `NUMERIC(12,2)` Audit | Bad payloads return `400`; duplicate milestone submission is idempotent (`ON CONFLICT DO NOTHING`); 100% `NUMERIC(12,2)` monetary columns (`0` floats) | See [`tests/TEST_REPORT.md`](tests/TEST_REPORT.md) |

---

## 6. Future-Proofing & Security Checklist

- [x] **Parameterized SQL Only:** Every PostgreSQL node uses `$1, $2...` query replacements with explicit type casts (`::text`, `::bigint`, `::numeric(12,2)`). Zero SQL string interpolation.
- [x] **Penny-Exact Monetary Arithmetic:** All rate-card, overage-fee, and contract-budget columns use `NUMERIC(12,2)` (`0` floating-point columns in `proj08_agency`).
- [x] **Zero Hardcoded Secrets or URLs:** All credentials use n8n's encrypted credential store (`postgres`, `s3`, `smtp`); service endpoints resolve via `$env.*`.
- [x] **Single-Approver & Token Enforcement:** Both feedback submission (`/webhook/p08/client-feedback`) and Change Order e-acceptance (`/webhook/p08/accept-co`) enforce locked `approver_email` + high-entropy token matching, returning HTTP `403` on mismatch.
- [x] **Idempotency & Error Handling:** `ON CONFLICT DO NOTHING` prevents duplicate milestones/timers; every fallible webhook node wires `onError: 'continueErrorOutput'` to structured `4xx`/`5xx` JSON responses; Sub-WF 3 owns the global `errorTrigger` logging to `proj08_agency.workflow_errors`.
- [x] **Pinned Docker Tags Only:** `postgres:16.8-alpine`, `gotenberg/gotenberg:8.17.3`, `coollabsio/minio:RELEASE.2025-10-15T17-29-55Z`, `axllent/mailpit:v1.33.1`, `docker.n8n.io/n8nio/n8n:2.49.6` — zero `:latest` tags anywhere.
- [x] **Repository Hygiene:** `.gitignore` excludes `.env`, `.shared.env`, keys, and caches; `.env.example` contains placeholder values only.

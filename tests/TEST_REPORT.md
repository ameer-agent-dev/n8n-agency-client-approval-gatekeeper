# Project 08 End-to-End Verification Report

- **Project:** `n8n-08-agency-sla-revision-change-order`
- **PostgreSQL Schema:** `proj08_agency`
- **Run Timestamp (UTC):** `2026-11-26T16:39:51.919372+00:00`
- **Overall Result:** **PASS (6/6 scenarios passed)**
- **Stack Cost:** `$0/month` (n8n CE `2.49.6`, PostgreSQL `16.8`, MinIO `agency-artifacts`, Gotenberg `8.17.3`, Mailpit SMTP/API, Mock Sink)

---

## 1. Scenario Results Matrix

| ID | Scenario | Status | HTTP Codes | Real n8n Execution IDs | Verification Evidence |
| :--- | :--- | :---: | :--- | :--- | :--- |
| `S1` | Milestone Registration + Mailpit Token Email + Unauthorized Approver 403 Block | **PASS** | `SUBMIT=200, UNAUTH=403` | `parent:1742`, `sla_init:1743`, `router_403:1744` | Registered MS-HOME-20261126163951 (approver=elena.approver@client.local, SLA timer #1 RUNNING, Mailpit token email ID=47sJSIWctXJH45xszuN8ki); blocked colleague.bob@client.local with HTTP 403, revision_count remained 0/2, alert emailed (ID=7J6tL9xEewye6BQxtuhqPd) & posted to mock-sink |
| `S2` | Designated Approver Revisions 1 of 2 and 2 of 2 Increment Counter Cleanly | **PASS** | `REV1=200, REV2=200` | `rev1:1745`, `rev2:1746` | Counter transitioned 0 -> 1 -> 2 (max_rounds=2, remaining=0, status=IN_REVISION); proj08_agency.revision_cycles recorded rounds [1, 2] with REVISION_ACCEPTED |
| `S3` | Revision 3 of 2 -> Sub-WF 3 Change Order PDF (MinIO + Mailpit) + HOLD_AWAITING_CO + PM Sign-Off | **PASS** | `REV3=200, PM_SIGNOFF=200` | `router:1747`, `sub3_co:1748`, `pm_signoff:1749` | Issued CO-MS-HOME-20261126163951-R3-1748 ($850.00 @ $175.00/hr), milestone -> HOLD_AWAITING_CO; Gotenberg PDF archived at agency-artifacts/change-orders/PRJ-ACME-2026/change_order_CO-MS-HOME-20261126163951-R3-1748.pdf (109459 bytes) & emailed via Mailpit (ID=63CaZvqMstxRMIRJpH7KcX, attachment=change_order_CO-MS-HOME-20261126163951-R3-1748.pdf 109459 bytes); PM HITL sign-off recorded (pm_signed_off=true) |
| `S4` | Client E-Acceptance Clears Hold + Final Approved Gotenberg Receipt PDF | **PASS** | `CO_403=403, ACCEPT_CO=200, APPROVED=200` | `accept_co:1751`, `approved_pdf:1752` | Rejected unauthorized CO signer (403); elena.approver@client.local accepted CO-MS-HOME-20261126163951-R3-1748 -> HOLD_AWAITING_CO -> IN_PROGRESS_CO_APPROVED (max_rounds 2->3); final Approved generated Gotenberg Receipt PDF at agency-artifacts/approval-receipts/PRJ-ACME-2026/approval_receipt_MS-HOME-20261126163951_1752.pdf (82571 bytes) & Mailpit ID=5xJjf9KR1tRpZdsI1LzQ3I (approval_receipt_MS-HOME-20261126163951_1752.pdf 82571 bytes) |
| `S5` | Fast-Mode SLA Countdown (24h -> 48h -> 72h Breach) + HITL Queue-Pause | **PASS** | `SUB=200, SWEEPS=200/200/200, DEC=200` | `sweep1:1755`, `sweep2:1756`, `sweep3:1757`, `hitl_dec:1758` | Swept MS-SLA-20261126163951 (WARNING_48H -> BREACH_72H_PENDING_HITL -> BREACH_72H_PENDING_HITL, all 3 timestamps set); Account Lead HITL 'Send Queue-Pause Notice' transitioned milestone & SLA timer to QUEUED_PAUSED (Mailpit breach ID=6QG4moPDS2CqGb2dtZHccF, pause notice ID=7V5lSeEZzh2lOwd9x81DRp, mock-sink verified) |
| `S6` | Validation 400 + Idempotent Replay + PostgreSQL NUMERIC(12,2) Monetary Audit | **PASS** | `BAD_REQ=400, REPLAY=200, SQL=OK` | `replay:1760` | Malformed feedback rejected with HTTP 400; duplicate MS-HOME-20261126163951 replay returned is_new_registration=false (1 DB row); audited 6 monetary columns strictly NUMERIC(12,2) (0 floats) |

---

## 2. Live PostgreSQL `proj08_agency.deliverable_milestones` Snapshot

| Milestone Code | Project | Locked Approver | Revisions | Status | Approval Receipt PDF (MinIO) |
| :--- | :--- | :--- | :---: | :--- | :--- |
| `MS-HOME-20261126163951` | `PRJ-ACME-2026` | `elena.approver@client.local` | `2/3` | `APPROVED` | `approval-receipts/PRJ-ACME-2026/approval_receipt_MS-HOME-20261126163951_1752.pdf` |
| `MS-SLA-20261126163951` | `PRJ-NOVA-2026` | `marcus.approver@nova.local` | `0/2` | `QUEUED_PAUSED` | `—` |

---

## 3. Live PostgreSQL `proj08_agency.change_orders` & `sla_timers` Snapshot

### Change Orders
| CO Code | Milestone | Round | Rate Card | Overage Fee | PM Sign-Off | Status | MinIO PDF Key |
| :--- | :--- | :---: | :---: | :---: | :---: | :--- | :--- |
| `CO-MS-HOME-20261126163951-R3-1748` | `MS-HOME-20261126163951` | `3` | `$175.00/hr` | `$850.00` | `True` | `ACCEPTED` | `change-orders/PRJ-ACME-2026/change_order_CO-MS-HOME-20261126163951-R3-1748.pdf` |

### SLA Timers
| Milestone Code | Escalation Stage | SLA Status | Account Lead HITL Decision |
| :--- | :--- | :--- | :--- |
| `MS-HOME-20261126163951` | `COMPLETED` | `COMPLETED` | `—` |
| `MS-SLA-20261126163951` | `PAUSED_QUEUED` | `QUEUED_PAUSED` | `Send Queue-Pause Notice` |

---

## 4. Captured Live n8n Executions (`n8n_app.execution_entity`)

| Execution ID | Workflow ID | Workflow Name | Status | Mode | Started At (UTC) |
| :--- | :--- | :--- | :---: | :--- | :--- |
| `1761` | `SlTDCDhO78qGwvKE` | Monitor Client Feedback SLA and Queue Pause | `success` | `integrated` | `2026-11-26T16:40:14.387+00:00` |
| `1760` | `cZClfDYNDhkQUcEN` | Orchestrate Agency Milestone Gatekeeper | `success` | `webhook` | `2026-11-26T16:40:14.29+00:00` |
| `1759` | `yvwcJKwmX1s8EnAS` | Enforce Single Approver and Route Revisions | `success` | `webhook` | `2026-11-26T16:40:14.174+00:00` |
| `1758` | `SlTDCDhO78qGwvKE` | Monitor Client Feedback SLA and Queue Pause | `success` | `webhook` | `2026-11-26T16:40:13.063+00:00` |
| `1757` | `SlTDCDhO78qGwvKE` | Monitor Client Feedback SLA and Queue Pause | `success` | `webhook` | `2026-11-26T16:40:12.004+00:00` |
| `1756` | `SlTDCDhO78qGwvKE` | Monitor Client Feedback SLA and Queue Pause | `success` | `webhook` | `2026-11-26T16:40:10.234+00:00` |
| `1755` | `SlTDCDhO78qGwvKE` | Monitor Client Feedback SLA and Queue Pause | `success` | `webhook` | `2026-11-26T16:40:08.682+00:00` |
| `1754` | `SlTDCDhO78qGwvKE` | Monitor Client Feedback SLA and Queue Pause | `success` | `integrated` | `2026-11-26T16:40:06.85+00:00` |
| `1753` | `cZClfDYNDhkQUcEN` | Orchestrate Agency Milestone Gatekeeper | `success` | `webhook` | `2026-11-26T16:40:06.699+00:00` |
| `1752` | `yvwcJKwmX1s8EnAS` | Enforce Single Approver and Route Revisions | `success` | `webhook` | `2026-11-26T16:40:05.126+00:00` |
| `1751` | `uwiFeLx2h9zAyJ6m` | Generate Agency Change Order and Handle Sign-Off | `success` | `webhook` | `2026-11-26T16:40:04.253+00:00` |
| `1750` | `uwiFeLx2h9zAyJ6m` | Generate Agency Change Order and Handle Sign-Off | `success` | `webhook` | `2026-11-26T16:40:03.978+00:00` |
| `1749` | `uwiFeLx2h9zAyJ6m` | Generate Agency Change Order and Handle Sign-Off | `success` | `webhook` | `2026-11-26T16:40:03.624+00:00` |
| `1748` | `uwiFeLx2h9zAyJ6m` | Generate Agency Change Order and Handle Sign-Off | `success` | `integrated` | `2026-11-26T16:40:01.468+00:00` |
| `1747` | `yvwcJKwmX1s8EnAS` | Enforce Single Approver and Route Revisions | `success` | `webhook` | `2026-11-26T16:40:01.23+00:00` |
| `1746` | `yvwcJKwmX1s8EnAS` | Enforce Single Approver and Route Revisions | `success` | `webhook` | `2026-11-26T16:39:59.055+00:00` |
| `1745` | `yvwcJKwmX1s8EnAS` | Enforce Single Approver and Route Revisions | `success` | `webhook` | `2026-11-26T16:39:58.799+00:00` |
| `1744` | `yvwcJKwmX1s8EnAS` | Enforce Single Approver and Route Revisions | `success` | `webhook` | `2026-11-26T16:39:56.573+00:00` |
| `1743` | `SlTDCDhO78qGwvKE` | Monitor Client Feedback SLA and Queue Pause | `success` | `integrated` | `2026-11-26T16:39:54.79+00:00` |
| `1742` | `cZClfDYNDhkQUcEN` | Orchestrate Agency Milestone Gatekeeper | `success` | `webhook` | `2026-11-26T16:39:54.526+00:00` |

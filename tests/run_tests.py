#!/usr/bin/env python3
"""
End-to-End Test Suite for Project 08:
Agency Client Feedback SLA, Revision-Cap Enforcement & Automated Queue-Pause / Change-Order Gatekeeper

100% Python standard library (zero third-party pip packages required).
Parallel-safe: uses isolated `/webhook/p08` mock-sink channel, unique per-run milestone codes,
and never clears global Mailpit/mock-sink state.

Verifies 6 comprehensive live scenarios against http://localhost:5678:
  S1: Milestone submission -> Mailpit tokenized link + SLA timer + Unauthorized colleague 403 block
  S2: Authorized Revision 1 of 2 and Revision 2 of 2 pass cleanly and increment Postgres counter
  S3: Revision 3 of 2 triggers Sub-WF 3 Change Order PDF (Gotenberg -> MinIO -> Mailpit) +
      HOLD_AWAITING_CO + PM HITL Sign-Off (/webhook/p08/pm-co-signoff)
  S4: Unauthorized CO signer 403 + Client e-acceptance clears HOLD_AWAITING_CO ->
      IN_PROGRESS_CO_APPROVED + Final Approved Gotenberg Approval Receipt PDF (MinIO + Mailpit)
  S5: Fast-mode SLA countdown (24h -> 48h -> 72h breach) + Account Lead HITL
      Send Queue-Pause Notice -> QUEUED_PAUSED in Postgres, Mailpit, and mock-sink
  S6: Input validation 400 + Idempotent milestone replay + PostgreSQL NUMERIC(12,2) monetary audit

Automatically writes tests/TEST_REPORT.md with real n8n execution IDs, HTTP codes, and Postgres proof.
"""

from __future__ import annotations

import datetime as dt
import json
import os
import pathlib
import subprocess
import sys
import time
import urllib.error
import urllib.request
from typing import Any

TESTS_DIR = pathlib.Path(__file__).resolve().parent
REPO_DIR = TESTS_DIR.parent

N8N_BASE = os.environ.get("N8N_BASE_URL", "http://localhost:5678").rstrip("/")
MAILPIT_API = os.environ.get("MAILPIT_API_URL", "http://localhost:8025").rstrip("/")
MOCK_SINK_API = os.environ.get("MOCK_SINK_URL", "http://localhost:8091").rstrip("/")
SCHEMA = "proj08_agency"
BUCKET = "agency-artifacts"


def _http_json(
    method: str,
    url: str,
    payload: dict[str, Any] | None = None,
    timeout: int = 45,
) -> tuple[int, Any]:
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    headers = {"Accept": "application/json"}
    if data is not None:
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, method=method, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            try:
                return resp.status, json.loads(raw) if raw else {}
            except json.JSONDecodeError:
                return resp.status, raw
    except urllib.error.HTTPError as err:
        raw = err.read().decode("utf-8", errors="replace")
        try:
            return err.code, json.loads(raw) if raw else {}
        except json.JSONDecodeError:
            return err.code, raw


def _psql(sql: str, db: str = "n8n_portfolio", tuples_only: bool = True) -> str:
    """Execute SQL inside shared-postgres via WSL2 docker exec (zero Windows psycopg2 needed)."""
    flags = ["-U", "n8n_admin", "-d", db, "-v", "ON_ERROR_STOP=1"]
    if tuples_only:
        flags.extend(["-t", "-A"])
    cmd = ["wsl", "-d", "Ubuntu", "--", "docker", "exec", "-i", "shared-postgres", "psql", *flags]
    proc = subprocess.run(cmd, input=sql, text=True, capture_output=True, check=False)
    if proc.returncode != 0:
        raise RuntimeError(f"psql failed ({proc.returncode}): {proc.stderr.strip()}")
    return proc.stdout.strip()


def _psql_json(sql: str, db: str = "n8n_portfolio") -> list[dict[str, Any]]:
    wrapped = f"SELECT COALESCE(json_agg(t), '[]'::json)::text FROM ({sql}) t;"
    out = _psql(wrapped, db=db, tuples_only=True)
    if not out:
        return []
    return json.loads(out)


def _minio_object_exists(bucket: str, key: str) -> bool:
    """Verify object exists in shared-minio storage directory."""
    safe_key = key.lstrip("/").replace("..", "")
    cmd = [
        "wsl",
        "-d",
        "Ubuntu",
        "--",
        "docker",
        "exec",
        "shared-minio",
        "sh",
        "-c",
        f"test -e '/data/{bucket}/{safe_key}' && echo FOUND || echo MISSING",
    ]
    proc = subprocess.run(cmd, text=True, capture_output=True, check=False)
    return "FOUND" in proc.stdout


def _get_sink_p08_messages() -> list[dict[str, Any]]:
    status, data = _http_json("GET", f"{MOCK_SINK_API}/messages?channel=p08&limit=250")
    if status != 200 or not isinstance(data, dict):
        return []
    return data.get("messages", [])


def _find_mailpit_message(
    subject_contains: str,
    to_contains: str,
    require_pdf: bool = False,
    retries: int = 10,
) -> dict[str, Any] | None:
    for _ in range(retries):
        status, listing = _http_json("GET", f"{MAILPIT_API}/api/v1/messages?limit=80")
        if status == 200 and isinstance(listing, dict):
            for m in listing.get("messages", []):
                subj = str(m.get("Subject", ""))
                tos = [str(r.get("Address", "")).lower() for r in m.get("To", [])]
                if subject_contains in subj and any(to_contains.lower() in t for t in tos):
                    msg_id = m.get("ID")
                    st2, detail = _http_json("GET", f"{MAILPIT_API}/api/v1/message/{msg_id}")
                    if st2 == 200 and isinstance(detail, dict):
                        if not require_pdf:
                            return detail
                        atts = detail.get("Attachments") or []
                        pdfs = [
                            a for a in atts
                            if str(a.get("FileName", "")).lower().endswith(".pdf")
                            and int(a.get("Size", 0)) > 1000
                        ]
                        if pdfs:
                            return detail
        time.sleep(0.8)
    return None


def _get_recent_n8n_executions(since_iso: str) -> list[dict[str, Any]]:
    sql = f"""
    SELECT e.id::text AS execution_id,
           e."workflowId" AS workflow_id,
           w.name AS workflow_name,
           e.status,
           e.mode,
           e."startedAt"
    FROM execution_entity e
    JOIN workflow_entity w ON w.id = e."workflowId"
    WHERE (
        w.name LIKE '%Agency%'
        OR w.name LIKE '%Single Approver%'
        OR w.name LIKE '%Feedback SLA%'
        OR w.name LIKE '%Change Order%'
    )
      AND e."startedAt" >= '{since_iso}'::timestamptz
    ORDER BY e.id DESC
    LIMIT 50
    """
    try:
        return _psql_json(sql, db="n8n_app")
    except Exception:
        return []


def reset_database() -> None:
    schema_sql = (REPO_DIR / "sql" / "schema.sql").read_text(encoding="utf-8")
    seed_sql = (REPO_DIR / "sql" / "seed_test_data.sql").read_text(encoding="utf-8")
    _psql(schema_sql)
    _psql(
        f"TRUNCATE {SCHEMA}.revision_cycles, {SCHEMA}.sla_timers, {SCHEMA}.change_orders, "
        f"{SCHEMA}.deliverable_milestones, {SCHEMA}.workflow_errors RESTART IDENTITY CASCADE;"
    )
    _psql(seed_sql)
    print("[OK] Reset proj08_agency schema and seeded PRJ-ACME-2026 & PRJ-NOVA-2026 ($175.00/hr, $850.00 overage, max_rounds=2)")


def run_all() -> int:
    run_started = dt.datetime.now(dt.timezone.utc)
    run_started_iso = run_started.isoformat()
    run_tag = run_started.strftime("%Y%m%d%H%M%S")
    ms_main = f"MS-HOME-{run_tag}"
    ms_sla = f"MS-SLA-{run_tag}"
    approver_email = "elena.approver@client.local"
    unauthorized_email = "colleague.bob@client.local"
    results: list[dict[str, Any]] = []

    print("=== Project 08 End-to-End Test Suite ===")
    reset_database()

    feedback_token = ""
    co_code = ""
    acceptance_token = ""

    # -------------------------------------------------------------------------
    # Scenario 1: Submit Milestone -> Mailpit Token Email + Unauthorized 403 Guard
    # -------------------------------------------------------------------------
    print(f"\n--- Scenario 1: Milestone Registration & Unauthorized Approver 403 Guard ({ms_main}) ---")
    try:
        st_sub, res_sub = _http_json(
            "POST",
            f"{N8N_BASE}/webhook/p08/submit-milestone",
            {
                "project_code": "PRJ-ACME-2026",
                "milestone_code": ms_main,
                "title": "Homepage High-Fidelity Prototype v1",
                "deliverable_url": f"https://preview.agency.local/acme/{ms_main.lower()}",
                "submitted_by": "pm.lead@agency.local",
            },
        )
        assert st_sub == 200, f"submit-milestone expected 200, got {st_sub}: {res_sub}"
        assert res_sub.get("ok") is True and res_sub.get("approver_email") == approver_email
        assert res_sub.get("max_rounds") == 2 and res_sub.get("revision_count") == 0
        assert res_sub.get("status") == "AWAITING_CLIENT_FEEDBACK"
        feedback_token = str(res_sub.get("feedback_token") or "")
        assert len(feedback_token) >= 16, f"Expected non-empty feedback_token, got: {res_sub}"

        # Confirm SLA timer created in Postgres
        sla_rows = _psql_json(
            f"SELECT id, milestone_code, sla_status, escalation_stage "
            f"FROM {SCHEMA}.sla_timers WHERE milestone_code = '{ms_main}'"
        )
        assert len(sla_rows) == 1 and sla_rows[0]["sla_status"] == "RUNNING", f"Unexpected sla_timers: {sla_rows}"

        # Confirm Mailpit tokenized client feedback email arrived
        mail_init = _find_mailpit_message(ms_main, approver_email)
        assert mail_init is not None, f"Tokenized milestone email for {ms_main} not found in Mailpit"
        mail_html = str(mail_init.get("HTML") or mail_init.get("Text") or "")
        assert feedback_token in mail_html, "Feedback token missing from client review email"

        # Unauthorized colleague attempts to submit Changes Requested -> HTTP 403!
        st_403, res_403 = _http_json(
            "POST",
            f"{N8N_BASE}/webhook/p08/client-feedback",
            {
                "milestone_code": ms_main,
                "feedback_token": feedback_token,
                "submitter_email": unauthorized_email,
                "decision": "Changes Requested",
                "feedback_summary": "Can we make the logo 3x bigger and change the font to Comic Sans?",
            },
        )
        assert st_403 == 403, f"Unauthorized colleague expected HTTP 403, got {st_403}: {res_403}"
        assert res_403.get("error") == "unauthorized_approver", f"Unexpected 403 body: {res_403}"
        assert res_403.get("revision_count") == 0, f"Revision counter should stay 0: {res_403}"

        # Verify Postgres counter unchanged and audit log recorded REJECTED_403
        ms_row = _psql_json(
            f"SELECT revision_count, max_rounds, status FROM {SCHEMA}.deliverable_milestones "
            f"WHERE milestone_code = '{ms_main}'"
        )
        assert ms_row[0]["revision_count"] == 0, f"Expected revision_count=0 after 403, got {ms_row}"
        rej_rows = _psql_json(
            f"SELECT submitter_email, is_authorized_approver, action_taken "
            f"FROM {SCHEMA}.revision_cycles WHERE milestone_code = '{ms_main}' AND action_taken = 'REJECTED_403'"
        )
        assert len(rej_rows) == 1 and rej_rows[0]["is_authorized_approver"] is False

        mail_block = _find_mailpit_message("Single-Approver Guard", approver_email)
        assert mail_block is not None, "Primary approver unauthorized-attempt alert not found in Mailpit"

        sink_msgs = _get_sink_p08_messages()
        unauth_events = [
            m for m in sink_msgs
            if isinstance(m.get("body"), dict)
            and m["body"].get("event") == "unauthorized_feedback_rejected"
            and m["body"].get("milestone_code") == ms_main
        ]
        assert len(unauth_events) >= 1, "Expected mock-sink unauthorized_feedback_rejected event"

        results.append({
            "id": "S1",
            "name": "Milestone Registration + Mailpit Token Email + Unauthorized Approver 403 Block",
            "passed": True,
            "http_codes": f"SUBMIT={st_sub}, UNAUTH={st_403}",
            "execution_ids": [
                f"parent:{res_sub.get('parent_execution_id')}",
                f"sla_init:{res_sub.get('sla_execution_id')}",
                f"router_403:{res_403.get('router_execution_id')}",
            ],
            "evidence": (
                f"Registered {ms_main} (approver={approver_email}, SLA timer #{sla_rows[0]['id']} RUNNING, "
                f"Mailpit token email ID={mail_init.get('ID')}); blocked {unauthorized_email} with HTTP 403, "
                f"revision_count remained 0/2, alert emailed (ID={mail_block.get('ID')}) & posted to mock-sink"
            ),
        })
        print("[PASS] Scenario 1 passed")
    except Exception as exc:
        results.append({
            "id": "S1",
            "name": "Milestone Registration + Mailpit Token Email + Unauthorized Approver 403 Block",
            "passed": False,
            "http_codes": "ERR",
            "execution_ids": [],
            "evidence": str(exc),
        })
        print(f"[FAIL] Scenario 1 failed: {exc}")

    # -------------------------------------------------------------------------
    # Scenario 2: Designated Approver Revisions 1 of 2 and 2 of 2 Pass Cleanly
    # -------------------------------------------------------------------------
    print("\n--- Scenario 2: Authorized Revisions 1 of 2 and 2 of 2 ---")
    try:
        st_r1, res_r1 = _http_json(
            "POST",
            f"{N8N_BASE}/webhook/p08/client-feedback",
            {
                "milestone_code": ms_main,
                "feedback_token": feedback_token,
                "submitter_email": approver_email,
                "decision": "Changes Requested",
                "feedback_summary": "Round 1: Tighten hero subheadline spacing and use brand navy #0F172A for CTA.",
            },
        )
        assert st_r1 == 200, f"Revision 1 expected 200, got {st_r1}: {res_r1}"
        assert res_r1.get("action_taken") == "REVISION_ACCEPTED"
        assert res_r1.get("revision_count") == 1 and res_r1.get("remaining_rounds") == 1

        st_r2, res_r2 = _http_json(
            "POST",
            f"{N8N_BASE}/webhook/p08/client-feedback",
            {
                "milestone_code": ms_main,
                "feedback_token": feedback_token,
                "submitter_email": approver_email,
                "decision": "Changes Requested",
                "feedback_summary": "Round 2: Swap customer testimonial quote #2 and update footer copyright year.",
            },
        )
        assert st_r2 == 200, f"Revision 2 expected 200, got {st_r2}: {res_r2}"
        assert res_r2.get("action_taken") == "REVISION_ACCEPTED"
        assert res_r2.get("revision_count") == 2 and res_r2.get("remaining_rounds") == 0

        ms_row = _psql_json(
            f"SELECT revision_count, max_rounds, status FROM {SCHEMA}.deliverable_milestones "
            f"WHERE milestone_code = '{ms_main}'"
        )
        assert ms_row[0]["revision_count"] == 2 and ms_row[0]["status"] == "IN_REVISION"

        rev_rows = _psql_json(
            f"SELECT round_number, action_taken FROM {SCHEMA}.revision_cycles "
            f"WHERE milestone_code = '{ms_main}' AND action_taken = 'REVISION_ACCEPTED' ORDER BY round_number"
        )
        assert [r["round_number"] for r in rev_rows] == [1, 2], f"Unexpected revision rounds: {rev_rows}"

        results.append({
            "id": "S2",
            "name": "Designated Approver Revisions 1 of 2 and 2 of 2 Increment Counter Cleanly",
            "passed": True,
            "http_codes": f"REV1={st_r1}, REV2={st_r2}",
            "execution_ids": [
                f"rev1:{res_r1.get('router_execution_id')}",
                f"rev2:{res_r2.get('router_execution_id')}",
            ],
            "evidence": (
                f"Counter transitioned 0 -> 1 -> 2 (max_rounds=2, remaining=0, status=IN_REVISION); "
                f"proj08_agency.revision_cycles recorded rounds [1, 2] with REVISION_ACCEPTED"
            ),
        })
        print("[PASS] Scenario 2 passed")
    except Exception as exc:
        results.append({
            "id": "S2",
            "name": "Designated Approver Revisions 1 of 2 and 2 of 2 Increment Counter Cleanly",
            "passed": False,
            "http_codes": "ERR",
            "execution_ids": [],
            "evidence": str(exc),
        })
        print(f"[FAIL] Scenario 2 failed: {exc}")

    # -------------------------------------------------------------------------
    # Scenario 3: Revision 3 of 2 -> Sub-WF 3 Change Order PDF (MinIO + Mailpit) + HOLD_AWAITING_CO + PM Sign-Off
    # -------------------------------------------------------------------------
    print("\n--- Scenario 3: Revision 3 of 2 -> Sub-WF 3 Change Order PDF + HOLD_AWAITING_CO + PM Sign-Off ---")
    try:
        st_r3, res_r3 = _http_json(
            "POST",
            f"{N8N_BASE}/webhook/p08/client-feedback",
            {
                "milestone_code": ms_main,
                "feedback_token": feedback_token,
                "submitter_email": approver_email,
                "decision": "Changes Requested",
                "feedback_summary": "Round 3 (out-of-scope): Add interactive ROI calculator and custom video hero.",
            },
        )
        assert st_r3 == 200, f"Revision 3 expected 200, got {st_r3}: {res_r3}"
        assert res_r3.get("action_taken") == "CHANGE_ORDER_TRIGGERED", f"Expected CHANGE_ORDER_TRIGGERED: {res_r3}"
        assert res_r3.get("milestone_status") == "HOLD_AWAITING_CO"
        assert res_r3.get("overage_fee") == "850.00", f"Expected $850.00 overage_fee, got {res_r3}"
        assert res_r3.get("hourly_rate") == "175.00"
        assert res_r3.get("client_email_sent") is True

        co_code = str(res_r3.get("co_code") or "")
        acceptance_token = str(res_r3.get("acceptance_token") or "")
        co_pdf_key = str(res_r3.get("pdf_minio_key") or "")
        co_pdf_size = int(res_r3.get("pdf_size_bytes") or 0)
        assert co_code.startswith(f"CO-{ms_main}-R3-"), f"Unexpected co_code: {co_code}"
        assert co_pdf_size > 5000, f"Expected Gotenberg Change Order PDF > 5KB, got {co_pdf_size}"
        assert _minio_object_exists(BUCKET, co_pdf_key), f"Change Order PDF missing in MinIO {BUCKET}/{co_pdf_key}"

        # Verify Mailpit Change Order email has PDF attachment & acceptance token
        co_mail = _find_mailpit_message(co_code, approver_email, require_pdf=True)
        assert co_mail is not None, f"Change Order PDF email for {co_code} not found in Mailpit"
        co_pdfs = [a for a in (co_mail.get("Attachments") or []) if str(a.get("FileName", "")).endswith(".pdf")]
        assert len(co_pdfs) >= 1 and int(co_pdfs[0].get("Size", 0)) > 5000
        assert acceptance_token in str(co_mail.get("HTML") or co_mail.get("Text") or "")

        # Verify Postgres state: milestone on HOLD_AWAITING_CO + change_orders row
        db_co = _psql_json(
            f"SELECT co.co_code, co.status AS co_status, "
            f"to_char(co.hourly_rate,'FM999999990.00') AS hr, "
            f"to_char(co.overage_fee,'FM999999990.00') AS fee, "
            f"co.pdf_minio_key, m.status AS ms_status "
            f"FROM {SCHEMA}.change_orders co "
            f"JOIN {SCHEMA}.deliverable_milestones m ON m.id = co.milestone_id "
            f"WHERE co.co_code = '{co_code}'"
        )
        assert len(db_co) == 1 and db_co[0]["ms_status"] == "HOLD_AWAITING_CO" and db_co[0]["fee"] == "850.00"

        # Exercise PM HITL Sign-Off (/webhook/p08/pm-co-signoff)
        st_pm, res_pm = _http_json(
            "POST",
            f"{N8N_BASE}/webhook/p08/pm-co-signoff",
            {
                "co_code": co_code,
                "decision": "approve_co",
                "pm_actor": "pm.lead@agency.local",
                "notes": "Confirmed Round 3 overage scope and $850.00 fee against MSA rate card.",
            },
        )
        assert st_pm == 200 and res_pm.get("pm_signed_off") is True, f"PM sign-off failed: {st_pm} {res_pm}"

        results.append({
            "id": "S3",
            "name": "Revision 3 of 2 -> Sub-WF 3 Change Order PDF (MinIO + Mailpit) + HOLD_AWAITING_CO + PM Sign-Off",
            "passed": True,
            "http_codes": f"REV3={st_r3}, PM_SIGNOFF={st_pm}",
            "execution_ids": [
                f"router:{res_r3.get('router_execution_id')}",
                f"sub3_co:{res_r3.get('co_execution_id')}",
                f"pm_signoff:{res_pm.get('execution_id')}",
            ],
            "evidence": (
                f"Issued {co_code} ($850.00 @ $175.00/hr), milestone -> HOLD_AWAITING_CO; "
                f"Gotenberg PDF archived at {BUCKET}/{co_pdf_key} ({co_pdf_size} bytes) & emailed via Mailpit "
                f"(ID={co_mail.get('ID')}, attachment={co_pdfs[0].get('FileName')} {co_pdfs[0].get('Size')} bytes); "
                f"PM HITL sign-off recorded (pm_signed_off=true)"
            ),
        })
        print("[PASS] Scenario 3 passed")
    except Exception as exc:
        results.append({
            "id": "S3",
            "name": "Revision 3 of 2 -> Sub-WF 3 Change Order PDF (MinIO + Mailpit) + HOLD_AWAITING_CO + PM Sign-Off",
            "passed": False,
            "http_codes": "ERR",
            "execution_ids": [],
            "evidence": str(exc),
        })
        print(f"[FAIL] Scenario 3 failed: {exc}")

    # -------------------------------------------------------------------------
    # Scenario 4: Client E-Acceptance Clears HOLD_AWAITING_CO + Final Approved Receipt PDF
    # -------------------------------------------------------------------------
    print("\n--- Scenario 4: Client E-Acceptance Clears Hold + Gotenberg Approval Receipt PDF ---")
    try:
        # 4a: Unauthorized signer attempting to accept CO must be rejected with HTTP 403
        st_co_403, res_co_403 = _http_json(
            "POST",
            f"{N8N_BASE}/webhook/p08/accept-co",
            {
                "co_code": co_code,
                "acceptance_token": acceptance_token,
                "signer_email": unauthorized_email,
                "signer_name": "Bob Colleague",
            },
        )
        assert st_co_403 == 403, f"Unauthorized CO signer expected 403, got {st_co_403}: {res_co_403}"

        # 4b: Designated approver e-accepts Change Order -> clears HOLD_AWAITING_CO -> IN_PROGRESS_CO_APPROVED
        st_acc, res_acc = _http_json(
            "POST",
            f"{N8N_BASE}/webhook/p08/accept-co",
            {
                "co_code": co_code,
                "acceptance_token": acceptance_token,
                "signer_email": approver_email,
                "signer_name": "Elena Vance",
            },
        )
        assert st_acc == 200, f"accept-co expected 200, got {st_acc}: {res_acc}"
        assert res_acc.get("co_status") == "ACCEPTED"
        assert res_acc.get("milestone_status") == "IN_PROGRESS_CO_APPROVED"
        assert res_acc.get("new_max_rounds") == 3

        db_after_co = _psql_json(
            f"SELECT m.status AS ms_status, m.max_rounds, co.status AS co_status, co.accepted_by_email "
            f"FROM {SCHEMA}.deliverable_milestones m "
            f"JOIN {SCHEMA}.change_orders co ON co.milestone_id = m.id "
            f"WHERE co.co_code = '{co_code}'"
        )
        assert db_after_co[0]["ms_status"] == "IN_PROGRESS_CO_APPROVED" and db_after_co[0]["co_status"] == "ACCEPTED"

        # 4c: Designated approver submits Final Approved -> Gotenberg Approval Receipt PDF in MinIO + Mailpit!
        st_app, res_app = _http_json(
            "POST",
            f"{N8N_BASE}/webhook/p08/client-feedback",
            {
                "milestone_code": ms_main,
                "feedback_token": feedback_token,
                "submitter_email": approver_email,
                "decision": "Approved",
                "feedback_summary": "Change Order updates verified; final homepage design formally approved.",
            },
        )
        assert st_app == 200, f"Approved feedback expected 200, got {st_app}: {res_app}"
        assert res_app.get("milestone_status") == "APPROVED"
        app_pdf_key = str(res_app.get("approval_pdf_minio_key") or "")
        app_pdf_size = int(res_app.get("pdf_size_bytes") or 0)
        assert app_pdf_key.startswith("approval-receipts/PRJ-ACME-2026/"), f"Unexpected approval_pdf_minio_key: {app_pdf_key}"
        assert app_pdf_size > 5000, f"Expected Approval Receipt PDF > 5KB, got {app_pdf_size}"
        assert _minio_object_exists(BUCKET, app_pdf_key), f"Approval Receipt PDF missing in MinIO {BUCKET}/{app_pdf_key}"

        app_mail = _find_mailpit_message(f"Approval Receipt: Milestone {ms_main}", approver_email, require_pdf=True)
        assert app_mail is not None, f"Approval Receipt PDF email for {ms_main} not found in Mailpit"
        app_pdfs = [a for a in (app_mail.get("Attachments") or []) if str(a.get("FileName", "")).endswith(".pdf")]

        results.append({
            "id": "S4",
            "name": "Client E-Acceptance Clears Hold + Final Approved Gotenberg Receipt PDF",
            "passed": True,
            "http_codes": f"CO_403={st_co_403}, ACCEPT_CO={st_acc}, APPROVED={st_app}",
            "execution_ids": [
                f"accept_co:{res_acc.get('execution_id')}",
                f"approved_pdf:{res_app.get('router_execution_id')}",
            ],
            "evidence": (
                f"Rejected unauthorized CO signer (403); {approver_email} accepted {co_code} -> "
                f"HOLD_AWAITING_CO -> IN_PROGRESS_CO_APPROVED (max_rounds 2->3); final Approved generated "
                f"Gotenberg Receipt PDF at {BUCKET}/{app_pdf_key} ({app_pdf_size} bytes) & Mailpit ID={app_mail.get('ID')} "
                f"({app_pdfs[0].get('FileName')} {app_pdfs[0].get('Size')} bytes)"
            ),
        })
        print("[PASS] Scenario 4 passed")
    except Exception as exc:
        results.append({
            "id": "S4",
            "name": "Client E-Acceptance Clears Hold + Final Approved Gotenberg Receipt PDF",
            "passed": False,
            "http_codes": "ERR",
            "execution_ids": [],
            "evidence": str(exc),
        })
        print(f"[FAIL] Scenario 4 failed: {exc}")

    # -------------------------------------------------------------------------
    # Scenario 5: Fast-Mode SLA Countdown (24h -> 48h -> 72h Breach) + HITL Queue-Pause
    # -------------------------------------------------------------------------
    print(f"\n--- Scenario 5: Fast-Mode SLA Countdown (24h -> 48h -> 72h) & Queue-Pause HITL ({ms_sla}) ---")
    try:
        st_s5_sub, res_s5_sub = _http_json(
            "POST",
            f"{N8N_BASE}/webhook/p08/submit-milestone",
            {
                "project_code": "PRJ-NOVA-2026",
                "milestone_code": ms_sla,
                "title": "Patient Onboarding Wireframes",
                "deliverable_url": f"https://preview.agency.local/nova/{ms_sla.lower()}",
                "submitted_by": "pm.lead@agency.local",
                "test_mode_seconds": 3,
            },
        )
        assert st_s5_sub == 200 and res_s5_sub.get("ok") is True, f"SLA milestone register failed: {st_s5_sub} {res_s5_sub}"

        # Tier 1: 24h reminder (1s in fast test mode)
        time.sleep(1.3)
        st_sw1, res_sw1 = _http_json("POST", f"{N8N_BASE}/webhook/p08/sla-sweep", {"milestone_code": ms_sla})
        assert st_sw1 == 200 and res_sw1.get("primary_stage") in ("REMINDER_24H", "WARNING_48H", "BREACH_72H_PENDING_HITL"), (
            f"Expected >= REMINDER_24H on sweep 1, got: {res_sw1}"
        )
        stage_1 = res_sw1.get("primary_stage")

        # Tier 2: 48h warning (2s in fast test mode)
        time.sleep(1.1)
        st_sw2, res_sw2 = _http_json("POST", f"{N8N_BASE}/webhook/p08/sla-sweep", {"milestone_code": ms_sla})
        assert st_sw2 == 200, f"Sweep 2 failed: {st_sw2} {res_sw2}"
        stage_2 = res_sw2.get("primary_stage")

        # Tier 3: 72h breach (3s in fast test mode)
        time.sleep(1.3)
        st_sw3, res_sw3 = _http_json("POST", f"{N8N_BASE}/webhook/p08/sla-sweep", {"milestone_code": ms_sla})
        assert st_sw3 == 200, f"Sweep 3 failed: {st_sw3} {res_sw3}"

        db_sla_breach = _psql_json(
            f"SELECT escalation_stage, sla_status, reminder_24h_sent_at IS NOT NULL AS r24, "
            f"warning_48h_sent_at IS NOT NULL AS w48, breach_72h_sent_at IS NOT NULL AS b72 "
            f"FROM {SCHEMA}.sla_timers WHERE milestone_code = '{ms_sla}'"
        )
        assert len(db_sla_breach) == 1
        assert db_sla_breach[0]["escalation_stage"] == "BREACH_72H_PENDING_HITL", f"Expected 72h breach: {db_sla_breach}"
        assert db_sla_breach[0]["sla_status"] == "AWAITING_HITL"
        assert db_sla_breach[0]["r24"] and db_sla_breach[0]["w48"] and db_sla_breach[0]["b72"]

        breach_mail = _find_mailpit_message(f"BREACH_72H_PENDING_HITL", "account.director@agency.local")
        assert breach_mail is not None, "Account Lead 72h breach HITL email not found in Mailpit"

        # Account Lead HITL Decision -> Send Queue-Pause Notice -> QUEUED_PAUSED
        st_dec, res_dec = _http_json(
            "POST",
            f"{N8N_BASE}/webhook/p08/sla-decision",
            {
                "milestone_code": ms_sla,
                "decision": "Send Queue-Pause Notice",
                "actor": "account.director@agency.local",
                "notes": "Client exceeded 72h feedback window; releasing sprint capacity until feedback resumes.",
            },
        )
        assert st_dec == 200, f"sla-decision expected 200, got {st_dec}: {res_dec}"
        assert res_dec.get("milestone_status") == "QUEUED_PAUSED"
        assert res_dec.get("sla_status") == "QUEUED_PAUSED"

        db_paused = _psql_json(
            f"SELECT m.status AS ms_status, s.sla_status, s.hitl_decision, s.hitl_decided_by "
            f"FROM {SCHEMA}.deliverable_milestones m "
            f"JOIN {SCHEMA}.sla_timers s ON s.milestone_id = m.id "
            f"WHERE m.milestone_code = '{ms_sla}'"
        )
        assert db_paused[0]["ms_status"] == "QUEUED_PAUSED" and db_paused[0]["sla_status"] == "QUEUED_PAUSED"

        pause_mail = _find_mailpit_message(f"QUEUED_PAUSED", "marcus.approver@nova.local")
        assert pause_mail is not None, "Client Queue-Pause notice email not found in Mailpit"

        sink_msgs = _get_sink_p08_messages()
        pause_events = [
            m for m in sink_msgs
            if isinstance(m.get("body"), dict)
            and m["body"].get("event") == "sla_hitl_decision_applied"
            and m["body"].get("milestone_code") == ms_sla
            and m["body"].get("milestone_status") == "QUEUED_PAUSED"
        ]
        assert len(pause_events) >= 1, "Expected mock-sink sla_hitl_decision_applied event"

        results.append({
            "id": "S5",
            "name": "Fast-Mode SLA Countdown (24h -> 48h -> 72h Breach) + HITL Queue-Pause",
            "passed": True,
            "http_codes": f"SUB={st_s5_sub}, SWEEPS={st_sw1}/{st_sw2}/{st_sw3}, DEC={st_dec}",
            "execution_ids": [
                f"sweep1:{res_sw1.get('execution_id')}",
                f"sweep2:{res_sw2.get('execution_id')}",
                f"sweep3:{res_sw3.get('execution_id')}",
                f"hitl_dec:{res_dec.get('execution_id')}",
            ],
            "evidence": (
                f"Swept {ms_sla} ({stage_1} -> {stage_2} -> BREACH_72H_PENDING_HITL, all 3 timestamps set); "
                f"Account Lead HITL 'Send Queue-Pause Notice' transitioned milestone & SLA timer to QUEUED_PAUSED "
                f"(Mailpit breach ID={breach_mail.get('ID')}, pause notice ID={pause_mail.get('ID')}, mock-sink verified)"
            ),
        })
        print("[PASS] Scenario 5 passed")
    except Exception as exc:
        results.append({
            "id": "S5",
            "name": "Fast-Mode SLA Countdown (24h -> 48h -> 72h Breach) + HITL Queue-Pause",
            "passed": False,
            "http_codes": "ERR",
            "execution_ids": [],
            "evidence": str(exc),
        })
        print(f"[FAIL] Scenario 5 failed: {exc}")

    # -------------------------------------------------------------------------
    # Scenario 6: Validation 400 + Idempotent Replay + NUMERIC(12,2) Schema Audit
    # -------------------------------------------------------------------------
    print("\n--- Scenario 6: Validation 400 + Idempotent Replay + NUMERIC(12,2) Schema Audit ---")
    try:
        # 6a: Malformed feedback payload -> HTTP 400
        st_400, res_400 = _http_json(
            "POST",
            f"{N8N_BASE}/webhook/p08/client-feedback",
            {"milestone_code": "", "submitter_email": "not-an-email", "decision": "MaybeLater"},
        )
        assert st_400 == 400 and res_400.get("error") == "validation_error", f"Expected 400 validation_error: {st_400} {res_400}"

        # 6b: Idempotent replay of already-registered milestone -> HTTP 200, is_new_registration=False, no duplicate row
        st_dup, res_dup = _http_json(
            "POST",
            f"{N8N_BASE}/webhook/p08/submit-milestone",
            {
                "project_code": "PRJ-ACME-2026",
                "milestone_code": ms_main,
                "title": "Homepage High-Fidelity Prototype v1",
                "deliverable_url": f"https://preview.agency.local/acme/{ms_main.lower()}",
            },
        )
        assert st_dup == 200 and res_dup.get("is_new_registration") is False, f"Expected idempotent replay: {st_dup} {res_dup}"
        dup_cnt = _psql_json(f"SELECT COUNT(*)::int AS cnt FROM {SCHEMA}.deliverable_milestones WHERE milestone_code = '{ms_main}'")
        assert dup_cnt[0]["cnt"] == 1, f"Duplicate milestone row created: {dup_cnt}"

        # 6c: Monetary precision audit (100% NUMERIC(12,2), 0 FLOAT/REAL/DOUBLE columns)
        money_cols = _psql_json(
            f"SELECT table_name, column_name, data_type, numeric_precision, numeric_scale "
            f"FROM information_schema.columns "
            f"WHERE table_schema = '{SCHEMA}' "
            f"AND column_name ~ '(^|_)(rate|fee|budget|amount|cost|price)(_|$)' "
            f"ORDER BY table_name, column_name"
        )
        assert len(money_cols) >= 6, f"Expected >=6 monetary columns in {SCHEMA}, found {len(money_cols)}"
        bad_money = [
            c for c in money_cols
            if c["data_type"] != "numeric" or c["numeric_precision"] != 12 or c["numeric_scale"] != 2
        ]
        assert not bad_money, f"Non-NUMERIC(12,2) monetary columns found: {bad_money}"

        float_cols = _psql_json(
            f"SELECT table_name, column_name, data_type FROM information_schema.columns "
            f"WHERE table_schema = '{SCHEMA}' AND data_type IN ('real', 'double precision')"
        )
        assert len(float_cols) == 0, f"Floating-point columns found in {SCHEMA}: {float_cols}"

        results.append({
            "id": "S6",
            "name": "Validation 400 + Idempotent Replay + PostgreSQL NUMERIC(12,2) Monetary Audit",
            "passed": True,
            "http_codes": f"BAD_REQ={st_400}, REPLAY={st_dup}, SQL=OK",
            "execution_ids": [f"replay:{res_dup.get('parent_execution_id')}"],
            "evidence": (
                f"Malformed feedback rejected with HTTP 400; duplicate {ms_main} replay returned "
                f"is_new_registration=false (1 DB row); audited {len(money_cols)} monetary columns strictly NUMERIC(12,2) (0 floats)"
            ),
        })
        print(f"[PASS] Scenario 6 passed ({len(money_cols)} NUMERIC(12,2) columns audited)")
    except Exception as exc:
        results.append({
            "id": "S6",
            "name": "Validation 400 + Idempotent Replay + PostgreSQL NUMERIC(12,2) Monetary Audit",
            "passed": False,
            "http_codes": "ERR",
            "execution_ids": [],
            "evidence": str(exc),
        })
        print(f"[FAIL] Scenario 6 failed: {exc}")

    # Capture live n8n executions & Postgres state snapshots
    recent_execs = _get_recent_n8n_executions(run_started_iso)
    ms_snapshot = _psql_json(
        f"SELECT milestone_code, project_code, approver_email, revision_count, max_rounds, status, "
        f"COALESCE(approval_pdf_minio_key, '') AS approval_pdf "
        f"FROM {SCHEMA}.deliverable_milestones ORDER BY id"
    )
    co_snapshot = _psql_json(
        f"SELECT co_code, milestone_code, revision_round_requested, "
        f"to_char(hourly_rate,'FM999999990.00') AS hourly_rate, "
        f"to_char(overage_fee,'FM999999990.00') AS overage_fee, "
        f"pm_signed_off, status, COALESCE(pdf_minio_key, '') AS pdf_key "
        f"FROM {SCHEMA}.change_orders ORDER BY id"
    )
    sla_snapshot = _psql_json(
        f"SELECT milestone_code, escalation_stage, sla_status, "
        f"COALESCE(hitl_decision, '') AS hitl_decision "
        f"FROM {SCHEMA}.sla_timers ORDER BY id"
    )

    passed_count = sum(1 for r in results if r["passed"])
    total_count = len(results)
    report_path = TESTS_DIR / "TEST_REPORT.md"
    _write_report(
        report_path=report_path,
        run_started=run_started,
        results=results,
        passed_count=passed_count,
        total_count=total_count,
        recent_execs=recent_execs,
        ms_snapshot=ms_snapshot,
        co_snapshot=co_snapshot,
        sla_snapshot=sla_snapshot,
    )
    print(f"\n=== Summary: {passed_count}/{total_count} scenarios passed -> {report_path} ===")
    return 0 if passed_count == total_count else 1


def _write_report(
    *,
    report_path: pathlib.Path,
    run_started: dt.datetime,
    results: list[dict[str, Any]],
    passed_count: int,
    total_count: int,
    recent_execs: list[dict[str, Any]],
    ms_snapshot: list[dict[str, Any]],
    co_snapshot: list[dict[str, Any]],
    sla_snapshot: list[dict[str, Any]],
) -> None:
    status_badge = "PASS" if passed_count == total_count else "FAIL"
    lines = [
        "# Project 08 End-to-End Verification Report",
        "",
        "- **Project:** `n8n-08-agency-sla-revision-change-order`",
        "- **PostgreSQL Schema:** `proj08_agency`",
        f"- **Run Timestamp (UTC):** `{run_started.isoformat()}`",
        f"- **Overall Result:** **{status_badge} ({passed_count}/{total_count} scenarios passed)**",
        "- **Stack Cost:** `$0/month` (n8n CE `2.49.6`, PostgreSQL `16.8`, MinIO `agency-artifacts`, Gotenberg `8.17.3`, Mailpit SMTP/API, Mock Sink)",
        "",
        "---",
        "",
        "## 1. Scenario Results Matrix",
        "",
        "| ID | Scenario | Status | HTTP Codes | Real n8n Execution IDs | Verification Evidence |",
        "| :--- | :--- | :---: | :--- | :--- | :--- |",
    ]
    for r in results:
        st = "PASS" if r["passed"] else "FAIL"
        ex = ", ".join(f"`{e}`" for e in r["execution_ids"]) if r["execution_ids"] else "—"
        ev = str(r["evidence"]).replace("|", "\\|")
        lines.append(f"| `{r['id']}` | {r['name']} | **{st}** | `{r['http_codes']}` | {ex} | {ev} |")

    lines.extend([
        "",
        "---",
        "",
        "## 2. Live PostgreSQL `proj08_agency.deliverable_milestones` Snapshot",
        "",
        "| Milestone Code | Project | Locked Approver | Revisions | Status | Approval Receipt PDF (MinIO) |",
        "| :--- | :--- | :--- | :---: | :--- | :--- |",
    ])
    for row in ms_snapshot:
        lines.append(
            f"| `{row['milestone_code']}` | `{row['project_code']}` | `{row['approver_email']}` | "
            f"`{row['revision_count']}/{row['max_rounds']}` | `{row['status']}` | "
            f"`{row['approval_pdf'] or '—'}` |"
        )

    lines.extend([
        "",
        "---",
        "",
        "## 3. Live PostgreSQL `proj08_agency.change_orders` & `sla_timers` Snapshot",
        "",
        "### Change Orders",
        "| CO Code | Milestone | Round | Rate Card | Overage Fee | PM Sign-Off | Status | MinIO PDF Key |",
        "| :--- | :--- | :---: | :---: | :---: | :---: | :--- | :--- |",
    ])
    for row in co_snapshot:
        lines.append(
            f"| `{row['co_code']}` | `{row['milestone_code']}` | `{row['revision_round_requested']}` | "
            f"`${row['hourly_rate']}/hr` | `${row['overage_fee']}` | `{row['pm_signed_off']}` | "
            f"`{row['status']}` | `{row['pdf_key']}` |"
        )

    lines.extend([
        "",
        "### SLA Timers",
        "| Milestone Code | Escalation Stage | SLA Status | Account Lead HITL Decision |",
        "| :--- | :--- | :--- | :--- |",
    ])
    for row in sla_snapshot:
        lines.append(
            f"| `{row['milestone_code']}` | `{row['escalation_stage']}` | "
            f"`{row['sla_status']}` | `{row['hitl_decision'] or '—'}` |"
        )

    lines.extend([
        "",
        "---",
        "",
        "## 4. Captured Live n8n Executions (`n8n_app.execution_entity`)",
        "",
        "| Execution ID | Workflow ID | Workflow Name | Status | Mode | Started At (UTC) |",
        "| :--- | :--- | :--- | :---: | :--- | :--- |",
    ])
    for ex in recent_execs[:25]:
        lines.append(
            f"| `{ex['execution_id']}` | `{ex['workflow_id']}` | {ex['workflow_name']} | "
            f"`{ex['status']}` | `{ex['mode']}` | `{ex['startedAt']}` |"
        )

    report_path.write_text("\n".join(lines) + "\n", encoding="utf-8")


if __name__ == "__main__":
    sys.exit(run_all())

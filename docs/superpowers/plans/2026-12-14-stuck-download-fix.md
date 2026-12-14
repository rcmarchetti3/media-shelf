# Stuck Download Fix (Claude) — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans. Steps use checkbox (`- [ ]`) syntax.

**Goal:** A Fix dialog on *Stuck* items: Claude investigates Sonarr/Radarr read-only, proposes allowlisted steps, and MediaShelf runs them only after Apply.

**Architecture:** A pure policy module validates GET paths and proposed write steps. An agent module runs a manual Anthropic tool-use loop (`AsyncAnthropic.beta.messages.create`, fallbacks on) with two tools (`arr_get`, `propose_step`) and returns `{explanation, steps, stats}`. A jobs module runs investigations in the background (turntable_jobs pattern) and applies stored steps. Router: `POST /downloads/{item_id}/fix` → job id; `GET /downloads/fix/{job_id}`; `POST /downloads/fix/{job_id}/apply`. Frontend: `FixDialog` opened from the Stuck label.

**Tech Stack:** FastAPI, anthropic SDK 2.x (`claude-opus-5-5` via `settings.CLAUDE_MODEL`), httpx, React + base-ui dialog.

**Spec:** `docs/superpowers/specs/2026-12-14-stuck-download-fix-design.md`

## Global Constraints
- No write to Sonarr/Radarr before Apply; Apply runs only the server-stored steps of that job.
- Allowlist exactly as the spec; `deleteFiles` rejected anywhere (query or body).
- Admin only; feature off unless Seerr, the item's arr, and `ANTHROPIC_API_KEY` are configured.
- Caps: 15 model turns, 180 s per investigation, 20 KB per tool result, 10 proposed steps.
- Copy: plain sentence case, no emoji; dialog follows design system.

## Review Focus
1. Prompt injection via release names / file names / log text in tool results → still only allowlisted steps; nothing runs before Apply. (Task 1 tests on validator; Task 2 test that writes are never sent during investigate.)
2. Path tricks: `/api/v3/../config`, absolute URLs, `//host`, encoded dots → rejected. (Task 1.)
3. Apply after TTL / twice / for another user's job → 404/409, no calls. (Task 3.)
4. Claude refusal, API error, no key, turn/time cap → job ends `failed` with a readable message. (Task 2/3.)
5. A step fails mid-Apply → later steps not run, per-step results reported. (Task 3.)

---

### Task 1: Policy (pure)
**Files:** create `backend/app/services/stuck_fix/policy.py`, test `backend/tests/test_stuck_fix_policy.py`.
**Produces:** `class StepRejected(ValueError)`; `normalize_get(path: str) -> str` (raises `StepRejected`); `validate_step(service: str, method: str, path: str, query: dict[str,str], body: dict | None) -> None`.
Tests: GET `/api/v3/queue` ok; `/api/v3/../config`, `/api/v1/x`, `http://x/api/v3/queue`, `/api/v3/%2e%2e/config` rejected; POST command ManualImport/MoviesSearch ok, `DeleteSeries`/unknown name rejected; DELETE `/api/v3/queue/12` ok with allowed params, rejected with `deleteFiles=true` or unknown param; POST `/api/v3/release` ok; DELETE `/api/v3/series/3`, PUT anything, `/api/v3/config/...` rejected; body containing `deleteFiles` (nested) rejected; service not sonarr/radarr rejected.

### Task 2: Agent loop
**Files:** create `backend/app/services/stuck_fix/agent.py`, test `backend/tests/test_stuck_fix_agent.py`; add `ArrClient.get_json(path, query)` / `send(method, path, query, body)` in `arr.py` (tests in `test_arr.py`).
**Produces:** `@dataclass Step(service, method, path, query, body, summary)`; `@dataclass Investigation(explanation: str, steps: list[Step], stats: dict)`; `async def investigate(context: dict, arrs: dict[str, ArrClient], client=None) -> Investigation`; `class FixFailed(Exception)` (message is user-facing).
Tests with a fake Anthropic client scripting responses: arr_get runs a GET and returns truncated JSON; propose_step valid → recorded, not sent (fake arr asserts no `send`); invalid → `is_error` tool_result and not recorded; end_turn text → explanation; turn cap → FixFailed; refusal → FixFailed; >10 steps rejected.

### Task 3: Jobs + router
**Files:** create `backend/app/services/stuck_fix/jobs.py`; modify `backend/app/api/v1/downloads/router.py`; test `backend/tests/test_stuck_fix_jobs.py`, extend `test_downloads.py`.
**Produces:** `start_fix(user_id, item) -> str`; `get_job(job_id, user_id) -> dict | None` (`{status: running|ready|failed|applying|applied, explanation, steps:[{summary}], results, message}`); `async def apply(job_id, user_id) -> dict`. Endpoints per Architecture; `fix_enabled` flag added to status response.
Tests: apply runs steps in order and stops at first failure; second apply → 409; other user → 404; expired → 404; start for non-stuck/non-eligible → 422; no key → 503.

### Task 4: Fix dialog
**Files:** create `frontend/src/components/FixDialog.tsx`, extend `lib/downloads.ts`; Stuck label becomes a button when `fix_enabled`; used on Up Next and item page. Poll job every 2 s while running/applying. After apply, refresh states.
Verify on dev stack: open Fix on a real stuck show (faked Up Next state) up to the proposal screen — **do not Apply** without Rich choosing the item.

### Task 5: Deploy (Rich's OK) after `ANTHROPIC_API_KEY` is in live `.env`.

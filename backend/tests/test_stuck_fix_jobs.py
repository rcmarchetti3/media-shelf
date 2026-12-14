import asyncio
import uuid
from datetime import timedelta

import pytest

from app.models import CollectionItem
from app.services.external.arr import ArrError
from app.services.stuck_fix import jobs
from app.services.stuck_fix.agent import FixFailed, Investigation, Step

USER = uuid.uuid4()


def _item(media_type="movie"):
    return CollectionItem(id=uuid.uuid4(), user_id=USER, media_type=media_type, status="want_to_watch",
                          external_id="769", title="GoodFellas")


class FakeArr:
    kind = "radarr"

    def __init__(self, fail_on=None, command_status=None, queue_gone=False):
        self.sends, self.fail_on = [], fail_on
        self.command_status = command_status or {"status": "completed", "result": "successful"}
        self.queue_gone = queue_gone

    async def get_json(self, path, query=None):
        if path == "/api/v3/queue":
            records = [] if self.queue_gone else [
                {"id": 4, "movie": {"tmdbId": 769}, "movieId": 9, "title": "Goodfellas.mkv",
                 "trackedDownloadState": "importBlocked", "outputPath": "/downloads/complete/Goodfellas/",
                 "statusMessages": [{"messages": ["Manual Import required."]}], "downloadId": "abc", "size": 1, "sizeleft": 0},
                {"id": 5, "movie": {"tmdbId": 1}, "movieId": 2, "title": "Other"},
            ]
            return {"records": records}
        if path == "/api/v3/movie/9":
            return {"id": 9, "hasFile": False}
        if path.startswith("/api/v3/command/"):
            return self.command_status
        raise AssertionError(path)

    async def send(self, method, path, query, body):
        self.sends.append((method, path, query, body))
        if self.fail_on is not None and len(self.sends) == self.fail_on:
            raise ArrError("radarr refused (400): bad file")
        return 201, {"id": len(self.sends)}


def _steps(n):
    return [Step("radarr", "POST", "/api/v3/command", {}, {"name": "RefreshMovie", "movieIds": [9]},
                 f"Claude's step {i + 1}", "Radarr: refresh GoodFellas's details.") for i in range(n)]


async def _run(item, arr, investigation=None, error=None):
    seen = {}

    async def fake_investigate(context, arrs, client=None):
        seen["context"] = context
        if error:
            raise error
        return investigation

    job_id = jobs.start_fix(USER, item, arrs={"radarr": arr}, investigate_fn=fake_investigate)
    await asyncio.gather(*list(jobs._tasks))
    return job_id, seen


@pytest.fixture(autouse=True)
def clean(monkeypatch):
    monkeypatch.setattr(jobs, "COMMAND_POLL_SECONDS", 0.01)
    monkeypatch.setattr(jobs, "COMMAND_WAIT_SECONDS", 0.05)
    jobs._jobs.clear()
    yield
    jobs._jobs.clear()


def test_investigation_gets_only_this_items_queue_entries():
    async def go():
        _, seen = await _run(_item(), FakeArr(), Investigation("x", [], {}))
        return seen["context"]
    ctx = asyncio.run(go())
    assert ctx["title"] == "GoodFellas" and ctx["service"] == "radarr" and ctx["tmdb_id"] == "769"
    assert [r["id"] for r in ctx["queue"]] == [4]
    assert ctx["queue"][0]["statusMessages"] == [{"messages": ["Manual Import required."]}]


def test_job_ready_shows_summaries_not_raw_steps():
    async def go():
        job_id, _ = await _run(_item(), FakeArr(), Investigation("Needs import.", _steps(2), {"usd": 0.01}))
        return jobs.get_job(job_id, USER)
    view = asyncio.run(go())
    assert view["status"] == "ready"
    assert view["explanation"] == "Needs import."
    assert view["steps"] == [
        {"description": "Radarr: refresh GoodFellas's details.", "note": "Claude's step 1"},
        {"description": "Radarr: refresh GoodFellas's details.", "note": "Claude's step 2"},
    ]


def test_failed_investigation_has_message():
    async def go():
        job_id, _ = await _run(_item(), FakeArr(), error=FixFailed("Claude declined."))
        return jobs.get_job(job_id, USER)
    view = asyncio.run(go())
    assert view["status"] == "failed" and view["message"] == "Claude declined."


def test_unexpected_error_is_a_generic_failure():
    async def go():
        job_id, _ = await _run(_item(), FakeArr(), error=RuntimeError("boom"))
        return jobs.get_job(job_id, USER)
    view = asyncio.run(go())
    assert view["status"] == "failed" and "boom" not in view["message"]


def test_apply_runs_steps_in_order():
    arr = FakeArr()

    async def go():
        job_id, _ = await _run(_item(), arr, Investigation("x", _steps(2), {}))
        return await jobs.apply(job_id, USER, arrs={"radarr": arr})
    view = asyncio.run(go())
    assert [s[3] for s in arr.sends] == [{"name": "RefreshMovie", "movieIds": [9]}] * 2
    assert view["status"] == "applied"
    assert [r["ok"] for r in view["results"]] == [True, True]


def test_apply_stops_at_first_failure():
    arr = FakeArr(fail_on=1)

    async def go():
        job_id, _ = await _run(_item(), arr, Investigation("x", _steps(3), {}))
        return await jobs.apply(job_id, USER, arrs={"radarr": arr})
    view = asyncio.run(go())
    assert len(arr.sends) == 1
    assert view["status"] == "failed"
    assert view["results"][0]["ok"] is False and "bad file" in view["results"][0]["detail"]
    assert len(view["results"]) == 1


def test_apply_twice_is_a_conflict():
    arr = FakeArr()

    async def go():
        job_id, _ = await _run(_item(), arr, Investigation("x", _steps(1), {}))
        await jobs.apply(job_id, USER, arrs={"radarr": arr})
        with pytest.raises(jobs.JobConflict):
            await jobs.apply(job_id, USER, arrs={"radarr": arr})
    asyncio.run(go())
    assert len(arr.sends) == 1


def test_apply_with_no_steps_is_a_conflict():
    async def go():
        job_id, _ = await _run(_item(), FakeArr(), Investigation("Do it yourself.", [], {}))
        with pytest.raises(jobs.JobConflict):
            await jobs.apply(job_id, USER, arrs={"radarr": FakeArr()})
    asyncio.run(go())


def test_other_user_cannot_see_or_apply():
    arr = FakeArr()

    async def go():
        job_id, _ = await _run(_item(), arr, Investigation("x", _steps(1), {}))
        assert jobs.get_job(job_id, uuid.uuid4()) is None
        with pytest.raises(jobs.JobNotFound):
            await jobs.apply(job_id, uuid.uuid4(), arrs={"radarr": arr})
    asyncio.run(go())
    assert arr.sends == []


def test_expired_job_is_gone():
    arr = FakeArr()

    async def go():
        job_id, _ = await _run(_item(), arr, Investigation("x", _steps(1), {}))
        jobs._jobs[job_id]["created"] -= jobs.JOB_TTL + timedelta(seconds=1)
        assert jobs.get_job(job_id, USER) is None
        with pytest.raises(jobs.JobNotFound):
            await jobs.apply(job_id, USER, arrs={"radarr": arr})
    asyncio.run(go())
    assert arr.sends == []


def test_apply_while_running_is_a_conflict():
    async def go():
        gate = asyncio.Event()

        async def slow(context, arrs, client=None):
            await gate.wait()
            return Investigation("x", _steps(1), {})

        job_id = jobs.start_fix(USER, _item(), arrs={"radarr": FakeArr()}, investigate_fn=slow)
        await asyncio.sleep(0)
        with pytest.raises(jobs.JobConflict):
            await jobs.apply(job_id, USER, arrs={"radarr": FakeArr()})
        gate.set()
        await asyncio.gather(*list(jobs._tasks))
    asyncio.run(go())


def test_apply_reports_a_command_that_failed_after_queuing():
    arr = FakeArr(command_status={"status": "failed", "result": "unsuccessful", "message": "No files found"})

    async def go():
        job_id, _ = await _run(_item(), arr, Investigation("x", _steps(2), {}))
        return await jobs.apply(job_id, USER, arrs={"radarr": arr})
    view = asyncio.run(go())
    assert view["status"] == "failed"
    assert view["results"][0]["ok"] is False and "No files found" in view["results"][0]["detail"]
    assert len(arr.sends) == 1


def test_apply_says_when_a_command_is_still_running():
    arr = FakeArr(command_status={"status": "started"})

    async def go():
        job_id, _ = await _run(_item(), arr, Investigation("x", _steps(1), {}))
        return await jobs.apply(job_id, USER, arrs={"radarr": arr})
    view = asyncio.run(go())
    assert view["results"][0]["ok"] is True and "still running" in view["results"][0]["detail"].lower()


def test_apply_rechecks_and_refuses_when_things_changed():
    arr = FakeArr()

    async def go():
        job_id, _ = await _run(_item(), arr, Investigation("x", _steps(1), {}))
        arr.queue_gone = True
        return await jobs.apply(job_id, USER, arrs={"radarr": arr})
    view = asyncio.run(go())
    assert arr.sends == [] and view["status"] == "failed" and "changed" in view["message"]


def test_start_apply_runs_in_background_and_finishes():
    arr = FakeArr()

    async def go(monkeypatch_arrs):
        job_id, _ = await _run(_item(), arr, Investigation("x", _steps(1), {}))
        first = jobs.start_apply(job_id, USER)
        assert first["status"] == "applying"
        with pytest.raises(jobs.JobConflict):
            jobs.start_apply(job_id, USER)
        await asyncio.gather(*list(jobs._tasks))
        return jobs.get_job(job_id, USER)

    jobs_configured = jobs.configured_arrs
    jobs.configured_arrs = lambda: {"radarr": arr}
    try:
        view = asyncio.run(go(None))
    finally:
        jobs.configured_arrs = jobs_configured
    assert view["status"] == "applied" and len(arr.sends) == 1


def test_provider_switch(monkeypatch):
    from app.services.stuck_fix import agent, claude_code
    monkeypatch.setattr(jobs.settings, "FIX_PROVIDER", "claude_code")
    assert jobs.default_investigator() is claude_code.investigate_with_claude_code
    monkeypatch.setattr(jobs.settings, "FIX_PROVIDER", "api")
    assert jobs.default_investigator() is agent.investigate


def test_fix_ready_by_provider(monkeypatch):
    monkeypatch.setattr(jobs.settings, "FIX_PROVIDER", "claude_code")
    monkeypatch.setattr(jobs.settings, "FIX_RUNNER_URL", "")
    assert jobs.fix_ready() == (False, "Set FIX_RUNNER_URL and FIX_RUNNER_SECRET to use Fix.")
    monkeypatch.setattr(jobs.settings, "FIX_RUNNER_URL", "http://172.24.0.1:8790")
    monkeypatch.setattr(jobs.settings, "FIX_RUNNER_SECRET", "s")
    assert jobs.fix_ready() == (True, None)
    monkeypatch.setattr(jobs.settings, "FIX_PROVIDER", "api")
    monkeypatch.setattr(jobs.settings, "ANTHROPIC_API_KEY", "")
    assert jobs.fix_ready()[0] is False

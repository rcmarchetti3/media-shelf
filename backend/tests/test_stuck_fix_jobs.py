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

    def __init__(self, fail_on=None):
        self.sends, self.fail_on = [], fail_on

    async def get_json(self, path, query=None):
        return {"records": [
            {"id": 4, "movie": {"tmdbId": 769}, "title": "Goodfellas.mkv", "trackedDownloadState": "importBlocked",
             "statusMessages": [{"messages": ["Manual Import required."]}], "downloadId": "abc", "size": 1, "sizeleft": 0},
            {"id": 5, "movie": {"tmdbId": 1}, "title": "Other"},
        ]}

    async def send(self, method, path, query, body):
        self.sends.append((method, path, query, body))
        if self.fail_on is not None and len(self.sends) == self.fail_on:
            raise ArrError("radarr refused (400): bad file")
        return 201, {"id": len(self.sends)}


def _steps(n):
    return [Step("radarr", "POST", "/api/v3/command", {}, {"name": "RefreshMovie"}, f"Step {i + 1}") for i in range(n)]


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
def clean():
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
    assert view["steps"] == ["Step 1", "Step 2"]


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
    assert [s[3] for s in arr.sends] == [{"name": "RefreshMovie"}] * 2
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

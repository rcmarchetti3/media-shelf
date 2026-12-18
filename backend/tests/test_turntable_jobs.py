import asyncio
import random
import uuid
from datetime import UTC, datetime

from app.services import recommendation_store, turntable_jobs
from app.services.external.ollama import OllamaUnavailable
from app.services.turntable import Record
from app.services.turntable_jobs import MESSAGES, choose, get_job

NOW = datetime(2026, 12, 11, tzinfo=UTC)


def records(n):
    return [
        Record(id=uuid.uuid4(), title=f"R{i}", artist="A", year=None, genres=[], styles=[], tags=[],
               rating=None, is_favorite=False, last_played_at=None)
        for i in range(n)
    ]


class FakeClient:
    def __init__(self, answer=None, error=None, configured=True, pick_titles=None):
        self.answer, self.error, self.is_configured, self.calls = answer, error, configured, 0
        self.pick_titles, self.prompt_titles = pick_titles, []

    async def chat_json(self, system, user, schema):
        self.calls += 1
        if self.error:
            raise self.error
        # "3. A – R7 · never played" -> "R7"
        self.prompt_titles = [
            line.split(" – ", 1)[1].split(" · ")[0] for line in user.splitlines() if " – " in line
        ]
        if self.pick_titles:
            picks = [{"record": self.prompt_titles.index(t), "reason": t.lower()} for t in self.pick_titles]
            return {"picks": picks}, {}
        return self.answer, {}


def run(mood, recs, client, lock=None):
    return asyncio.run(_run(mood, recs, client, lock))


async def _run(mood, recs, client, lock):
    lock = lock or asyncio.Lock()
    return await choose(mood, recs, client=client, lock=lock, now=NOW, rng=random.Random(1))


def test_choose_uses_model_picks():
    recs = records(4)
    client = FakeClient(pick_titles=["R1", "R0"])
    result = run("mellow", recs, client)
    assert [p["record"] for p in result["picks"]] == [recs[1], recs[0]]
    assert [p["reason"] for p in result["picks"]] == ["r1", "r0"]
    assert result["fallback"] is False
    assert result["message"] is None


def test_choose_offline_falls_back():
    result = run("mellow", records(10), FakeClient(error=OllamaUnavailable("x")))
    assert result["fallback"] is True
    assert result["message"] == MESSAGES["offline"]
    assert len(result["picks"]) == 5
    assert all(p["reason"] is None for p in result["picks"])


def test_choose_busy_falls_back_without_calling():
    async def scenario():
        lock = asyncio.Lock()
        await lock.acquire()
        client = FakeClient({"picks": []})
        result = await choose("x", records(6), client=client, lock=lock, now=NOW, rng=random.Random(1))
        return result, client.calls

    result, calls = asyncio.run(scenario())
    assert result["message"] == MESSAGES["busy"]
    assert result["fallback"] is True
    assert calls == 0


def test_choose_unconfigured():
    result = run("x", records(6), FakeClient(configured=False))
    assert result["message"] == MESSAGES["unconfigured"]
    assert result["fallback"] is True


def test_choose_junk_falls_back():
    result = run("x", records(6), FakeClient({"picks": [{"record": 99, "reason": "x"}]}))
    assert result["message"] == MESSAGES["failed"]
    assert result["fallback"] is True


def test_choose_no_records():
    client = FakeClient({"picks": []})
    result = run("x", [], client)
    assert result == {"picks": [], "fallback": False, "message": MESSAGES["empty"]}
    assert client.calls == 0


def test_refreshing_flag_independent_of_lock():
    async def scenario():
        async with recommendation_store.model_lock:
            return recommendation_store.is_refreshing()

    assert asyncio.run(scenario()) is False


def test_get_job_other_user_is_none():
    a, b = uuid.uuid4(), uuid.uuid4()
    job_id = "job-test"
    turntable_jobs._jobs[job_id] = {"user_id": a, "created": datetime.now(UTC), "status": "pending", "result": None}
    try:
        assert get_job(b, job_id) is None
        assert get_job(a, job_id)["status"] == "pending"
    finally:
        turntable_jobs._jobs.pop(job_id, None)


def test_choose_shuffles_list_order():
    # Small models favour the top of a list; the database returns a fixed order
    recs = records(20)
    client = FakeClient(pick_titles=["R0"])
    run("x", recs, client)
    assert sorted(client.prompt_titles) == sorted(r.title for r in recs)
    assert client.prompt_titles != [r.title for r in recs]


def test_choose_malformed_output_falls_back():
    # Truncated JSON from the model surfaces as ValueError from json.loads
    result = run("x", records(6), FakeClient(error=ValueError("Expecting ',' delimiter")))
    assert result["fallback"] is True
    assert result["message"] == MESSAGES["failed"]


def test_choose_non_dict_output_falls_back():
    result = run("x", records(6), FakeClient(["not", "a", "dict"]))
    assert result["message"] == MESSAGES["failed"]


def test_choose_times_out_to_offline():
    class Hung(FakeClient):
        async def chat_json(self, system, user, schema):
            await asyncio.sleep(5)

    async def scenario():
        lock = asyncio.Lock()
        result = await choose("x", records(6), client=Hung(), lock=lock, now=NOW,
                              rng=random.Random(1), timeout=0.05)
        return result, lock.locked()

    result, still_locked = asyncio.run(scenario())
    assert result["message"] == MESSAGES["offline"]
    assert still_locked is False


def _run_with(monkeypatch, statuses):
    from contextlib import asynccontextmanager

    from app.models import CollectionItem

    items = [
        CollectionItem(id=uuid.uuid4(), media_type="vinyl", title=f"T{i}", status=s,
                       metadata_={}, tags=[], is_favorite=False)
        for i, s in enumerate(statuses)
    ]

    @asynccontextmanager
    async def fake_session():
        yield None

    async def fake_rows(_db, _user_id):
        return [(item, None) for item in items]

    seen = {}

    async def fake_choose(mood, recs, **_kw):
        seen["titles"] = [r.title for r in recs]
        return {"picks": [], "fallback": False, "message": None}

    monkeypatch.setattr(turntable_jobs, "async_session", fake_session)
    monkeypatch.setattr(turntable_jobs, "owned_vinyl_with_last_played", fake_rows)
    monkeypatch.setattr(turntable_jobs, "choose", fake_choose)
    job_id = "job-letting-go"
    turntable_jobs._jobs[job_id] = {"user_id": None, "created": NOW, "status": "pending", "result": None}
    asyncio.run(turntable_jobs._run(job_id, uuid.uuid4(), ""))
    assert turntable_jobs._jobs.pop(job_id)["status"] == "done"
    return seen["titles"]


def test_run_skips_letting_go(monkeypatch):
    assert _run_with(monkeypatch, [None, "letting_go", "owned"]) == ["T0", "T2"]


def test_run_all_letting_go_is_an_empty_shelf(monkeypatch):
    assert _run_with(monkeypatch, ["letting_go"]) == []

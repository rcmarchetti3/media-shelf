import asyncio
import json

import httpx
import pytest

from app.services.external.arr import ArrClient, ArrError, Progress, summarize_queue


def _rec(tmdb, download_id, size, left, state="downloading", status="ok", timeleft="01:00:00", key="series"):
    return {
        key: {"tmdbId": tmdb},
        "downloadId": download_id,
        "size": size,
        "sizeleft": left,
        "trackedDownloadState": state,
        "trackedDownloadStatus": status,
        "timeleft": timeleft,
    }


def test_season_pack_counts_once():
    # One SAB job listed once per episode
    records = [_rec(116799, "job1", 1000, 600) for _ in range(10)]
    assert summarize_queue(records, "series") == {
        "116799": Progress(percent=40, stuck=False, timeleft="01:00:00")
    }


def test_jobs_aggregate_and_slowest_timeleft_wins():
    records = [
        _rec(116799, "a", 1000, 0, timeleft="00:00:00"),
        _rec(116799, "b", 3000, 1500, timeleft="05:29:37"),
        _rec(116799, "c", 1000, 1000, timeleft="06:39:14"),
    ]
    p = summarize_queue(records, "series")["116799"]
    assert p.percent == 50  # 2500 left of 5000
    assert p.timeleft == "06:39:14"


def test_days_in_timeleft_sort_after_hours():
    records = [_rec(1, "a", 10, 5, timeleft="23:00:00"), _rec(1, "b", 10, 5, timeleft="1.02:00:00")]
    assert summarize_queue(records, "series")["1"].timeleft == "1.02:00:00"


def test_import_blocked_is_stuck():
    records = [_rec(10588, "x", 100, 0, state="importBlocked", key="movie")]
    assert summarize_queue(records, "movie")["10588"].stuck is True


def test_error_status_is_stuck():
    records = [_rec(1, "x", 100, 50, status="error")]
    assert summarize_queue(records, "series")["1"].stuck is True


def test_warning_alone_is_not_stuck():
    records = [_rec(1, "x", 100, 50, status="warning")]
    assert summarize_queue(records, "series")["1"].stuck is False


def test_zero_size_is_safe():
    assert summarize_queue([_rec(1, "x", 0, 0)], "series")["1"].percent == 0


def test_records_without_media_are_skipped():
    assert summarize_queue([{"downloadId": "x", "size": 1, "sizeleft": 1}], "series") == {}


def _client(handler, kind="radarr"):
    seen = []

    def wrapped(request):
        seen.append(request)
        return handler(request)

    return ArrClient(url="http://arr:7878/", api_key="k", kind=kind,
                     transport=httpx.MockTransport(wrapped)), seen


def test_radarr_queue_request():
    client, seen = _client(lambda r: httpx.Response(
        200, json={"records": [_rec(474764, "j", 100, 25, key="movie")]}))
    assert asyncio.run(client.queue_progress()) == {
        "474764": Progress(percent=75, stuck=False, timeleft="01:00:00")
    }
    assert seen[0].url.path == "/api/v3/queue"
    assert seen[0].url.params["includeMovie"] == "true"
    assert int(seen[0].url.params["pageSize"]) >= 1000
    assert seen[0].headers["X-Api-Key"] == "k"


def test_sonarr_includes_series():
    client, seen = _client(lambda r: httpx.Response(200, json={"records": []}), kind="sonarr")
    asyncio.run(client.queue_progress())
    assert seen[0].url.params["includeSeries"] == "true"


def test_error_raises():
    client, _ = _client(lambda r: httpx.Response(401, json={}))
    with pytest.raises(ArrError):
        asyncio.run(client.queue_progress())


def test_connect_error_raises():
    def boom(request):
        raise httpx.ConnectError("refused", request=request)

    client, _ = _client(boom)
    with pytest.raises(ArrError):
        asyncio.run(client.queue_progress())


def test_not_configured():
    assert ArrClient(url="", api_key="k", kind="sonarr").is_configured is False
    assert ArrClient(url="http://x", api_key="k", kind="sonarr").is_configured is True


def test_finished_but_not_importing_is_stuck():
    # Live case: completed in SAB, Sonarr can't import ("No files found are eligible…")
    rec = _rec(1, "x", 100, 0, state="importPending", status="warning", timeleft="00:00:00")
    rec["status"] = "completed"
    assert summarize_queue([rec], "series")["1"].stuck is True


def test_completed_and_importing_normally_is_not_stuck():
    rec = _rec(1, "x", 100, 0, state="importPending", status="ok")
    assert summarize_queue([rec], "series")["1"].stuck is False


def test_html_body_raises_arr_error():
    client, _ = _client(lambda r: httpx.Response(200, text="<html>login</html>"))
    with pytest.raises(ArrError):
        asyncio.run(client.queue_progress())


def test_list_body_raises_arr_error():
    client, _ = _client(lambda r: httpx.Response(200, json=[1, 2]))
    with pytest.raises(ArrError):
        asyncio.run(client.queue_progress())


def test_bad_field_types_raise_arr_error():
    client, _ = _client(lambda r: httpx.Response(
        200, json={"records": [{"movie": {"tmdbId": 1}, "downloadId": "x", "size": "big", "sizeleft": 1}]}))
    with pytest.raises(ArrError):
        asyncio.run(client.queue_progress())


def test_get_json_passes_query_and_key():
    client, seen = _client(lambda r: httpx.Response(200, json={"ok": 1}))
    assert asyncio.run(client.get_json("/api/v3/manualimport", {"downloadId": "abc"})) == {"ok": 1}
    assert seen[0].method == "GET"
    assert seen[0].url.path == "/api/v3/manualimport"
    assert seen[0].url.params["downloadId"] == "abc"
    assert seen[0].headers["X-Api-Key"] == "k"


def test_get_json_error_raises():
    client, _ = _client(lambda r: httpx.Response(404, text="nope"))
    with pytest.raises(ArrError):
        asyncio.run(client.get_json("/api/v3/x", {}))


def test_send_posts_json_body():
    client, seen = _client(lambda r: httpx.Response(201, json={"id": 7}))
    status, payload = asyncio.run(client.send("POST", "/api/v3/command", {}, {"name": "RefreshMovie"}))
    assert (status, payload) == (201, {"id": 7})
    assert json.loads(seen[0].content) == {"name": "RefreshMovie"}


def test_send_delete_with_query_and_empty_reply():
    client, seen = _client(lambda r: httpx.Response(200, text=""))
    status, payload = asyncio.run(client.send("DELETE", "/api/v3/queue/5", {"blocklist": "true"}, None))
    assert status == 200 and payload is None
    assert seen[0].method == "DELETE" and seen[0].url.params["blocklist"] == "true"


def test_send_error_raises_with_detail():
    client, _ = _client(lambda r: httpx.Response(400, json=[{"errorMessage": "bad file"}]))
    with pytest.raises(ArrError, match="bad file"):
        asyncio.run(client.send("POST", "/api/v3/command", {}, {"name": "ManualImport"}))

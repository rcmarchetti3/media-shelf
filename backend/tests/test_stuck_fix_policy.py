import pytest

from app.services.stuck_fix.policy import StepRejected, normalize_get, validate_step


def test_get_queue_ok():
    assert normalize_get("/api/v3/queue") == "/api/v3/queue"


@pytest.mark.parametrize("path", [
    "/api/v3/../config/host",
    "/api/v1/system/status",
    "http://evil/api/v3/queue",
    "//evil/api/v3/queue",
    "/api/v3/%2e%2e/config",
    "api/v3/queue",
    "/api/v3/queue?apikey=x",
])
def test_get_rejects_tricks(path):
    with pytest.raises(StepRejected):
        normalize_get(path)


@pytest.mark.parametrize("name", [
    "ManualImport", "DownloadedEpisodesScan", "DownloadedMoviesScan", "EpisodeSearch",
    "SeasonSearch", "SeriesSearch", "MoviesSearch", "RefreshSeries", "RefreshMovie",
])
def test_allowed_commands(name):
    body = {"name": name, "files": [{"path": "/d/a.mkv", "seriesId": 1}]} if name == "ManualImport" else {"name": name}
    validate_step("sonarr", "POST", "/api/v3/command", {}, body)


@pytest.mark.parametrize("name", ["DeleteSeries", "RenameFiles", "Backup", "", None])
def test_other_commands_rejected(name):
    with pytest.raises(StepRejected):
        validate_step("sonarr", "POST", "/api/v3/command", {}, {"name": name})


def test_manual_import_mode_must_be_known():
    validate_step("radarr", "POST", "/api/v3/command", {}, {"name": "ManualImport", "importMode": "move", "files": [{"path": "/d/a.mkv", "movieId": 1}]})
    with pytest.raises(StepRejected):
        validate_step("radarr", "POST", "/api/v3/command", {}, {"name": "ManualImport", "importMode": "hardlinkdelete"})


def test_remove_download_ok():
    validate_step("radarr", "DELETE", "/api/v3/queue/12", {"removeFromClient": "true", "blocklist": "true", "skipRedownload": "false"}, None)


def test_remove_download_rejects_delete_files_and_unknown_params():
    with pytest.raises(StepRejected):
        validate_step("radarr", "DELETE", "/api/v3/queue/12", {"deleteFiles": "true"}, None)
    with pytest.raises(StepRejected):
        validate_step("radarr", "DELETE", "/api/v3/queue/12", {"whatever": "1"}, None)


def test_remove_download_needs_numeric_id():
    with pytest.raises(StepRejected):
        validate_step("radarr", "DELETE", "/api/v3/queue/bulk", {}, None)


def test_grab_release_ok():
    validate_step("sonarr", "POST", "/api/v3/release", {}, {"guid": "abc", "indexerId": 3})


@pytest.mark.parametrize("method,path", [
    ("DELETE", "/api/v3/series/3"),
    ("DELETE", "/api/v3/movie/3"),
    ("DELETE", "/api/v3/episodefile/9"),
    ("DELETE", "/api/v3/moviefile/9"),
    ("PUT", "/api/v3/series/3"),
    ("POST", "/api/v3/config/host"),
    ("POST", "/api/v3/series"),
    ("GET", "/api/v3/queue"),
    ("PATCH", "/api/v3/queue/1"),
])
def test_everything_else_rejected(method, path):
    with pytest.raises(StepRejected):
        validate_step("sonarr", method, path, {}, {"name": "RefreshSeries"})


def test_nested_delete_files_rejected():
    with pytest.raises(StepRejected):
        validate_step("sonarr", "POST", "/api/v3/command", {}, {"name": "ManualImport", "files": [{"path": "x", "deleteFiles": True}]})


def test_unknown_service_rejected():
    with pytest.raises(StepRejected):
        validate_step("lidarr", "POST", "/api/v3/command", {}, {"name": "RefreshSeries"})


# --- review fixes: read allowlist, redaction, rebuilt bodies ---

from app.services.stuck_fix.policy import rebuild_body, redact  # noqa: E402


@pytest.mark.parametrize("path", [
    "/api/v3/config/host", "/api/v3/notification", "/api/v3/importlist", "/api/v3/filesystem",
    "/api/v3/indexer", "/api/v3/downloadclient", "/api/v3/system/backup", "/api/v3/log/file",
])
def test_secret_bearing_reads_rejected(path):
    with pytest.raises(StepRejected):
        normalize_get(path)


@pytest.mark.parametrize("path", [
    "/api/v3/queue", "/api/v3/queue/details", "/api/v3/manualimport", "/api/v3/history",
    "/api/v3/series/17", "/api/v3/movie/9", "/api/v3/episode/4795", "/api/v3/episodefile/3",
    "/api/v3/moviefile/3", "/api/v3/release", "/api/v3/parse", "/api/v3/command/55",
    "/api/v3/blocklist", "/api/v3/qualityprofile", "/api/v3/rootfolder", "/api/v3/health",
    "/api/v3/system/status", "/api/v3/diskspace",
])
def test_useful_reads_allowed(path):
    assert normalize_get(path) == path


def test_lookalike_prefix_rejected():
    with pytest.raises(StepRejected):
        normalize_get("/api/v3/queueconfig")


def test_redact_masks_secrets_anywhere():
    data = {"apiKey": "abc", "items": [{"webHookUrl": "https://discord/x", "title": "t"}],
            "AccessToken": "z", "password": "p", "nested": {"refreshToken": "r", "keep": 1}}
    out = redact(data)
    assert out["apiKey"] == out["AccessToken"] == out["password"] == "********"
    assert out["items"][0] == {"webHookUrl": "********", "title": "t"}
    assert out["nested"] == {"refreshToken": "********", "keep": 1}


def test_case_variant_duplicate_key_rejected():
    with pytest.raises(StepRejected):
        rebuild_body("/api/v3/command", {"name": "ManualImport", "Name": "ResetApiKey"})


def test_nested_duplicate_key_rejected():
    with pytest.raises(StepRejected):
        rebuild_body("/api/v3/command", {"name": "ManualImport", "files": [{"path": "/a", "PATH": "/b"}]})


def test_command_body_keeps_only_known_fields():
    assert rebuild_body("/api/v3/command", {"name": "RefreshMovie", "movieIds": [9], "sneaky": 1}) == {
        "name": "RefreshMovie", "movieIds": [9]}


def test_manual_import_files_keep_only_known_fields():
    body = rebuild_body("/api/v3/command", {"name": "ManualImport", "importMode": "auto", "files": [
        {"path": "/downloads/x/a.mkv", "movieId": 9, "quality": {"quality": {"id": 7}}, "languages": [{"id": 1}],
         "releaseGroup": "G", "downloadId": "d", "indexerFlags": 0, "rogue": True}]})
    assert body["files"] == [{"path": "/downloads/x/a.mkv", "movieId": 9, "quality": {"quality": {"id": 7}},
                              "languages": [{"id": 1}], "releaseGroup": "G", "downloadId": "d", "indexerFlags": 0}]


def test_ids_must_be_integers():
    with pytest.raises(StepRejected):
        rebuild_body("/api/v3/command", {"name": "RefreshMovie", "movieIds": ["9; drop"]})


def test_release_body_is_guid_and_indexer_only():
    assert rebuild_body("/api/v3/release", {"guid": "g", "indexerId": 3, "extra": 1}) == {"guid": "g", "indexerId": 3}
    with pytest.raises(StepRejected):
        rebuild_body("/api/v3/release", {"guid": "g"})


def test_validate_returns_rebuilt_body():
    method, path, query, body = validate_step("radarr", "POST", "/api/v3/command", {}, {"name": "MoviesSearch", "movieIds": [9], "x": 1})
    assert (method, path, query, body) == ("POST", "/api/v3/command", {}, {"name": "MoviesSearch", "movieIds": [9]})


def test_dotless_i_delete_files_rejected():
    with pytest.raises(StepRejected):
        validate_step("radarr", "DELETE", "/api/v3/queue/3", {"deleteF\u0131les": "true"}, None)


def test_queue_delete_values_must_be_booleans():
    with pytest.raises(StepRejected):
        validate_step("radarr", "DELETE", "/api/v3/queue/3", {"blocklist": "yes please"}, None)

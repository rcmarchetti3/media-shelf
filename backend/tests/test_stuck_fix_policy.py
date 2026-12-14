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
    validate_step("sonarr", "POST", "/api/v3/command", {}, {"name": name})


@pytest.mark.parametrize("name", ["DeleteSeries", "RenameFiles", "Backup", "", None])
def test_other_commands_rejected(name):
    with pytest.raises(StepRejected):
        validate_step("sonarr", "POST", "/api/v3/command", {}, {"name": name})


def test_manual_import_mode_must_be_known():
    validate_step("radarr", "POST", "/api/v3/command", {}, {"name": "ManualImport", "importMode": "move", "files": []})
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

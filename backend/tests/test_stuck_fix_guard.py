import asyncio

import pytest

from app.services.stuck_fix.guard import scope_from_context, vet
from app.services.stuck_fix.policy import StepRejected

OUT = "/downloads/complete/Goodfellas.1990/"
MOVIE_CTX = {"title": "GoodFellas", "service": "radarr", "queue": [
    {"id": 4, "title": "Goodfellas.1990.1080p", "movieId": 9, "outputPath": OUT}]}
SHOW_CTX = {"title": "Sesame Street", "service": "sonarr", "queue": [
    {"id": 7, "title": "Sesame.Street.S51E13", "seriesId": 17, "episodeId": 4795,
     "outputPath": "/downloads/complete/Sesame.Street.S51E13/"}]}


class FakeArr:
    def __init__(self, movie_has_file=False, episodes=None):
        self.movie_has_file = movie_has_file
        self.episodes = episodes or {4795: {"seriesId": 17, "hasFile": False}}
        self.reads = []

    async def get_json(self, path, query=None):
        self.reads.append(path)
        if path.startswith("/api/v3/movie/"):
            return {"id": int(path.rsplit("/", 1)[1]), "hasFile": self.movie_has_file}
        if path.startswith("/api/v3/episode/"):
            return self.episodes[int(path.rsplit("/", 1)[1])]
        raise AssertionError(path)


def _vet(ctx, method, path, query, body, arr=None):
    scope = scope_from_context(ctx)
    return asyncio.run(vet(ctx["service"], method, path, query, body, scope, arr or FakeArr()))


def _rejects(*args, **kw):
    with pytest.raises(StepRejected):
        _vet(*args, **kw)


def _import(path=OUT + "Goodfellas.mkv", movie_id=9):
    return {"name": "ManualImport", "importMode": "auto", "files": [{"path": path, "movieId": movie_id}]}


def test_movie_import_inside_download_ok_and_described():
    v = _vet(MOVIE_CTX, "POST", "/api/v3/command", {}, _import())
    assert v.body["files"][0]["path"] == OUT + "Goodfellas.mkv"
    assert "Goodfellas.mkv" in v.description and "GoodFellas" in v.description


def test_import_from_outside_the_download_rejected():
    _rejects(MOVIE_CTX, "POST", "/api/v3/command", {}, _import(path="/movies/Other (2001)/Other.mkv"))
    _rejects(MOVIE_CTX, "POST", "/api/v3/command", {}, _import(path=OUT + "../../movies/x.mkv"))
    _rejects(MOVIE_CTX, "POST", "/api/v3/command", {}, _import(path="/downloads/complete/Goodfellas.1990.evil/x.mkv"))


def test_import_into_another_movie_rejected():
    _rejects(MOVIE_CTX, "POST", "/api/v3/command", {}, _import(movie_id=10))


def test_import_over_an_existing_movie_file_rejected():
    _rejects(MOVIE_CTX, "POST", "/api/v3/command", {}, _import(), arr=FakeArr(movie_has_file=True))


def test_episode_import_checks_series_and_existing_files():
    body = {"name": "ManualImport", "files": [{"path": "/downloads/complete/Sesame.Street.S51E13/e.mkv",
                                                "seriesId": 17, "episodeIds": [4795]}]}
    assert _vet(SHOW_CTX, "POST", "/api/v3/command", {}, body).body["files"][0]["episodeIds"] == [4795]
    _rejects(SHOW_CTX, "POST", "/api/v3/command", {}, body, arr=FakeArr(episodes={4795: {"seriesId": 17, "hasFile": True}}))
    _rejects(SHOW_CTX, "POST", "/api/v3/command", {}, body, arr=FakeArr(episodes={4795: {"seriesId": 99, "hasFile": False}}))
    body["files"][0]["seriesId"] = 99
    _rejects(SHOW_CTX, "POST", "/api/v3/command", {}, body)


def test_episode_import_needs_episode_ids():
    body = {"name": "ManualImport", "files": [{"path": "/downloads/complete/Sesame.Street.S51E13/e.mkv", "seriesId": 17}]}
    _rejects(SHOW_CTX, "POST", "/api/v3/command", {}, body)


def test_scan_must_be_this_download_and_not_replace_files():
    ok = {"name": "DownloadedMoviesScan", "path": OUT}
    assert "rescan" in _vet(MOVIE_CTX, "POST", "/api/v3/command", {}, ok).description.lower()
    _rejects(MOVIE_CTX, "POST", "/api/v3/command", {}, {"name": "DownloadedMoviesScan", "path": "/movies"})
    _rejects(MOVIE_CTX, "POST", "/api/v3/command", {}, ok, arr=FakeArr(movie_has_file=True))
    _rejects(MOVIE_CTX, "POST", "/api/v3/command", {}, {"name": "DownloadedEpisodesScan", "path": OUT})


def test_searches_only_for_this_item():
    assert "search" in _vet(MOVIE_CTX, "POST", "/api/v3/command", {}, {"name": "MoviesSearch", "movieIds": [9]}).description.lower()
    _rejects(MOVIE_CTX, "POST", "/api/v3/command", {}, {"name": "MoviesSearch", "movieIds": [9, 10]})
    _vet(SHOW_CTX, "POST", "/api/v3/command", {}, {"name": "SeriesSearch", "seriesId": 17})
    _rejects(SHOW_CTX, "POST", "/api/v3/command", {}, {"name": "SeriesSearch", "seriesId": 18})
    _vet(SHOW_CTX, "POST", "/api/v3/command", {}, {"name": "EpisodeSearch", "episodeIds": [4795]})
    _rejects(SHOW_CTX, "POST", "/api/v3/command", {}, {"name": "EpisodeSearch", "episodeIds": [4795]},
             arr=FakeArr(episodes={4795: {"seriesId": 99, "hasFile": False}}))


def test_remove_only_this_items_download_and_say_what_happens():
    v = _vet(MOVIE_CTX, "DELETE", "/api/v3/queue/4", {"blocklist": "true", "skipRedownload": "false"}, None)
    assert "Goodfellas.1990.1080p" in v.description
    assert "SABnzbd" in v.description and "block" in v.description.lower() and "search" in v.description.lower()
    _rejects(MOVIE_CTX, "DELETE", "/api/v3/queue/5", {}, None)


def test_wrong_service_rejected():
    _rejects({**MOVIE_CTX, "service": "radarr"}, "POST", "/api/v3/command", {}, {"name": "RefreshSeries", "seriesId": 17})
    scope = scope_from_context(MOVIE_CTX)
    with pytest.raises(StepRejected):
        asyncio.run(vet("sonarr", "POST", "/api/v3/command", {}, {"name": "RefreshSeries", "seriesId": 9}, scope, FakeArr()))


def test_no_queue_records_means_no_changes():
    with pytest.raises(StepRejected):
        scope_from_context({"title": "x", "service": "radarr", "queue": []})

import uuid
from datetime import UTC, datetime
from zoneinfo import ZoneInfo

from app.models import CollectionItem
from app.services.year import build_year, month_pick, year_bucket

TZ = "America/New_York"


def _item(media_type="movie", status="watched", added=None, finished=None, **kw):
    added = added or datetime(2026, 5, 1, 12, tzinfo=UTC)
    return CollectionItem(
        id=uuid.uuid4(), user_id=uuid.uuid4(), media_type=media_type,
        title=kw.pop("title", "Heat"), image_url=kw.pop("image_url", "https://img/x.jpg"),
        metadata_=kw.pop("metadata_", {}), status=status, added_at=added,
        updated_at=added, finished_at=finished, tags=kw.pop("tags", []),
        notes=kw.pop("notes", None), rating=kw.pop("rating", None),
        is_favorite=kw.pop("is_favorite", False),
    )


def test_month_pick_december_stays_in_year():
    local = month_pick(2026, 12, TZ).astimezone(ZoneInfo(TZ))
    assert (local.year, local.month, local.day, local.hour) == (2026, 12, 15, 12)


def test_finished_late_dec31_eastern_counts():
    item = _item(finished=datetime(2027, 1, 1, 4, 30, tzinfo=UTC))
    assert year_bucket(item, 2026, TZ) == "finished"


def test_import_day_vinyl_excluded():
    item = _item("vinyl", "owned", added=datetime(2026, 3, 10, 15, tzinfo=UTC))
    assert year_bucket(item, 2026, TZ) is None


def test_vinyl_added_later_included():
    item = _item("vinyl", "owned", added=datetime(2026, 5, 2, 15, tzinfo=UTC))
    assert year_bucket(item, 2026, TZ) == "new_vinyl"


def test_vinyl_status_ignored():
    item = _item("vinyl", "completed", added=datetime(2026, 6, 1, 15, tzinfo=UTC))
    assert year_bucket(item, 2026, TZ) == "new_vinyl"


def test_in_progress_import_day_excluded_unless_marked():
    imported = datetime(2026, 3, 10, 15, tzinfo=UTC)
    assert year_bucket(_item("show", "watching", added=imported), 2026, TZ) is None
    marked = _item("show", "watching", added=imported, finished=datetime(2026, 4, 15, 16, tzinfo=UTC))
    assert year_bucket(marked, 2026, TZ) == "still_going"


def test_wishlist_never_included():
    item = _item("movie", "want_to_watch", finished=datetime(2026, 4, 1, tzinfo=UTC))
    assert year_bucket(item, 2026, TZ) is None


def test_finished_other_year_excluded():
    item = _item(finished=datetime(2025, 6, 1, tzinfo=UTC))
    assert year_bucket(item, 2026, TZ) is None


def test_build_year_public_fields_only():
    items = [
        _item("book", "completed", finished=datetime(2026, 7, 1, 16, tzinfo=UTC), title="Dune",
              notes="secret", tags=["x"], metadata_={"publish_year": 1965}),
        _item("show", "dropped", finished=datetime(2026, 2, 1, 16, tzinfo=UTC), title="Lost",
              metadata_={"first_air_date": "2004-09-22"}, is_favorite=True, rating=4),
        _item("show", "watching", added=datetime(2026, 8, 1, 16, tzinfo=UTC), title="Andor"),
    ]
    out = build_year(items, 2026, TZ)
    assert out["year"] == 2026
    assert [g["type"] for g in out["groups"]] == ["show", "book"]
    assert out["totals"] == {"show": 2, "book": 1}
    shows = out["groups"][0]["items"]
    assert [s["title"] for s in shows] == ["Lost", "Andor"]
    assert set(shows[0]) == {"title", "release_year", "image_url", "status_label",
                             "finished_month", "rating", "is_favorite"}
    assert shows[0]["status_label"] == "dropped"
    assert shows[0]["release_year"] == 2004
    assert shows[0]["finished_month"] == 2
    assert shows[1]["status_label"] == "still going"
    assert shows[1]["finished_month"] is None
    assert out["groups"][1]["items"][0]["release_year"] == 1965


# --- auto-set finished_at on status change ---
from app.services.year import apply_finish_transition  # noqa: E402

NOW = datetime(2026, 12, 14, 18, tzinfo=UTC)
EARLIER = datetime(2026, 6, 1, 16, tzinfo=UTC)


def test_marking_watched_sets_finished_at():
    item = _item("movie", "watched")
    apply_finish_transition(item, "want_to_watch", explicit=False, now=NOW)
    assert item.finished_at == NOW


def test_resaving_finished_keeps_date():
    item = _item("movie", "watched", finished=EARLIER)
    apply_finish_transition(item, "watched", explicit=False, now=NOW)
    assert item.finished_at == EARLIER


def test_explicit_date_wins():
    item = _item("movie", "watched", finished=EARLIER)
    apply_finish_transition(item, "want_to_watch", explicit=True, now=NOW)
    assert item.finished_at == EARLIER


def test_back_to_wishlist_clears():
    item = _item("movie", "want_to_watch", finished=EARLIER)
    apply_finish_transition(item, "watched", explicit=False, now=NOW)
    assert item.finished_at is None


def test_watched_to_dropped_keeps_date():
    item = _item("show", "dropped", finished=EARLIER)
    apply_finish_transition(item, "completed", explicit=False, now=NOW)
    assert item.finished_at == EARLIER


def test_in_progress_keeps_review_marker():
    item = _item("show", "watching", finished=EARLIER)
    apply_finish_transition(item, "watching", explicit=False, now=NOW)
    assert item.finished_at == EARLIER


# --- backfill planning ---
from app.scripts.backfill_finished_at import plan_backfill  # noqa: E402

GENRE_RESET = datetime(2026, 12, 11, 2, 40, tzinfo=UTC)
REAL = datetime(2026, 6, 17, 1, 0, tzinfo=UTC)


def test_backfill_uses_backup_date_when_already_finished():
    backup = {"a": ("watched", REAL)}
    live = [("a", "movie", "watched", GENRE_RESET, None)]
    assert plan_backfill(backup, live, TZ) == [("a", REAL)]


def test_backfill_uses_live_date_when_finished_after_backup():
    later = datetime(2026, 12, 12, 21, tzinfo=UTC)
    backup = {"a": ("watching", REAL)}
    live = [("a", "show", "completed", later, None), ("b", "movie", "watched", later, None)]
    assert plan_backfill(backup, live, TZ) == [("a", later), ("b", later)]


def test_backfill_skips_import_day():
    imported = datetime(2026, 3, 10, 18, tzinfo=UTC)
    assert plan_backfill({"a": ("completed", imported)}, [("a", "book", "completed", GENRE_RESET, None)], TZ) == []


def test_backfill_skips_vinyl_and_already_set():
    backup = {"v": ("owned", REAL), "s": ("watched", REAL)}
    live = [("v", "vinyl", "completed", REAL, None), ("s", "movie", "watched", REAL, REAL),
            ("w", "movie", "want_to_watch", REAL, None)]
    assert plan_backfill(backup, live, TZ) == []

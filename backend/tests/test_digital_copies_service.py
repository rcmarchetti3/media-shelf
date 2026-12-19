import asyncio
import uuid
from datetime import datetime, timedelta, timezone

from app.models import CollectionItem
from app.services import digital_copies as dc
from app.services.external.lidarr import AlbumNotFound, LidarrError
from app.services.musicbrainz_album import ALBUM_KEY, MusicBrainzUnavailable

GROUP = "0228aef5-0a09-369a-b848-349567572fa5"
NOW = datetime(2026, 12, 18, 12, 0, tzinfo=timezone.utc)


class Scalars:
    def __init__(self, items):
        self.items = items

    def all(self):
        return self.items


class Result:
    def __init__(self, items):
        self.items = items

    def scalars(self):
        return Scalars(self.items)


class StubDB:
    def __init__(self, items):
        self.items, self.commits = items, 0

    async def execute(self, _query):
        return Result(self.items)

    async def commit(self):
        self.commits += 1


class FakeLidarr:
    def __init__(self, errors=None):
        self.errors, self.requested = errors or {}, []

    async def request(self, mbid):
        self.requested.append(mbid)
        if mbid in self.errors:
            raise self.errors[mbid]
        return "requested"


class FakeMB:
    """Matches every record to its title (as a stand-in ID); None for titles in `missing`."""

    def __init__(self, missing=(), busy=()):
        self.missing, self.busy = set(missing), set(busy)

    async def album_id(self, item):
        if item.title in self.busy:
            raise MusicBrainzUnavailable("503")
        if item.title in self.missing:
            return None
        item.metadata_ = {**(item.metadata_ or {}), ALBUM_KEY: item.title}
        return item.title


def _vinyl(title="Thing", status="owned", metadata=None, media_type="vinyl"):
    return CollectionItem(id=uuid.uuid4(), user_id=uuid.uuid4(), media_type=media_type, status=status,
                          title=title, metadata_=metadata or {}, external_id="1")


def _skipped(reason, ago, **extra):
    return {dc.SKIPPED_KEY: (NOW - ago).isoformat(), dc.SKIP_REASON_KEY: reason, **extra}


def _run(items, lidarr=None, mb=None, limit=dc.BATCH_SIZE):
    db = StubDB(items)
    counts = asyncio.run(dc.run_batch(db, lidarr or FakeLidarr(), mb or FakeMB(), now=NOW, limit=limit))
    return counts, db


def test_due_owned_vinyl_not_yet_sent():
    assert dc.is_due(_vinyl(), NOW)


def test_not_due_wishlist_other_media_or_already_sent():
    assert not dc.is_due(_vinyl(status="wishlist"), NOW)
    assert not dc.is_due(_vinyl(media_type="movie"), NOW)
    assert not dc.is_due(_vinyl(metadata={dc.REQUESTED_KEY: NOW.isoformat()}), NOW)


def test_no_match_retried_after_a_week():
    assert not dc.is_due(_vinyl(metadata=_skipped("no_match", timedelta(days=6))), NOW)
    assert dc.is_due(_vinyl(metadata=_skipped("no_match", timedelta(days=7))), NOW)


def test_no_match_retried_now_when_id_added_by_hand():
    assert dc.is_due(_vinyl(metadata=_skipped("no_match", timedelta(hours=1), **{ALBUM_KEY: GROUP})), NOW)


def test_lidarr_lookup_retried_after_a_day():
    assert not dc.is_due(_vinyl(metadata=_skipped("lidarr_lookup", timedelta(hours=23))), NOW)
    assert dc.is_due(_vinyl(metadata=_skipped("lidarr_lookup", timedelta(days=1))), NOW)


def test_batch_requests_and_notes_each_record():
    a, b = _vinyl("A"), _vinyl("B")
    lidarr = FakeLidarr()
    counts, db = _run([a, b], lidarr)
    assert counts == {"requested": 2, "no_match": 0, "lidarr_lookup": 0}
    assert lidarr.requested == ["A", "B"]
    assert a.metadata_[dc.REQUESTED_KEY] == NOW.isoformat()
    assert db.commits == 2


def test_batch_skips_unmatched_and_lookup_failures():
    unmatched, missing = _vinyl("Nope"), _vinyl("Gone")
    counts, _ = _run([unmatched, missing], FakeLidarr(errors={"Gone": AlbumNotFound("x")}), FakeMB(missing={"Nope"}))
    assert counts == {"requested": 0, "no_match": 1, "lidarr_lookup": 1}
    assert unmatched.metadata_[dc.SKIP_REASON_KEY] == "no_match"
    assert missing.metadata_[dc.SKIP_REASON_KEY] == "lidarr_lookup"
    assert dc.REQUESTED_KEY not in missing.metadata_


def test_success_after_skip_clears_skip_note():
    item = _vinyl("A", metadata=_skipped("lidarr_lookup", timedelta(days=2)))
    _run([item])
    assert dc.SKIPPED_KEY not in item.metadata_ and dc.SKIP_REASON_KEY not in item.metadata_
    assert item.metadata_[dc.REQUESTED_KEY]


def test_batch_stops_when_lidarr_unreachable():
    a, b = _vinyl("A"), _vinyl("B")
    lidarr = FakeLidarr(errors={"A": LidarrError("down")})
    counts, db = _run([a, b], lidarr)
    assert counts == {"requested": 0, "no_match": 0, "lidarr_lookup": 0}
    assert lidarr.requested == ["A"]
    assert dc.REQUESTED_KEY not in a.metadata_ and dc.SKIPPED_KEY not in a.metadata_
    assert a.metadata_[ALBUM_KEY] == "A"  # match kept for next time
    assert db.commits == 1


def test_batch_respects_limit_and_skips_done_records():
    done = _vinyl("Done", metadata={dc.REQUESTED_KEY: NOW.isoformat()})
    items = [done] + [_vinyl(str(n)) for n in range(5)]
    lidarr = FakeLidarr()
    counts, _ = _run(items, lidarr, limit=3)
    assert counts["requested"] == 3
    assert lidarr.requested == ["0", "1", "2"]


def test_batch_pauses_when_musicbrainz_busy_without_skipping():
    a, b, c = _vinyl("A"), _vinyl("B"), _vinyl("C")
    lidarr = FakeLidarr()
    counts, _ = _run([a, b, c], lidarr, FakeMB(busy={"B"}))
    assert counts == {"requested": 1, "no_match": 0, "lidarr_lookup": 0}
    assert lidarr.requested == ["A"]
    assert dc.SKIPPED_KEY not in b.metadata_  # tried again next run, not parked for a week
    assert dc.is_due(b, NOW) and dc.is_due(c, NOW)

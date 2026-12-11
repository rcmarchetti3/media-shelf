import random
import uuid
from datetime import UTC, datetime, timedelta

from app.models import CollectionItem
from app.services.turntable import (
    MAX_PICKS,
    Record,
    build_prompt,
    fallback_picks,
    fit_to_budget,
    normalize_mood,
    pick_schema,
    record_from_item,
    record_line,
    validate_picks,
)

NOW = datetime(2026, 12, 11, tzinfo=UTC)


def rec(title="Demo", artist="", days_ago=None, **kw):
    fields = dict(
        id=uuid.uuid4(), title=title, artist=artist, year=None, genres=[], styles=[], tags=[],
        rating=None, is_favorite=False,
        last_played_at=None if days_ago is None else NOW - timedelta(days=days_ago),
    )
    fields.update(kw)
    return Record(**fields)


def test_record_line_full():
    r = rec(
        "Kind of Blue", "Miles Davis", days_ago=94, year=1959, genres=["Jazz"], styles=["Modal"],
        tags=["late-night"], rating=5, is_favorite=True,
    )
    assert record_line(12, r, NOW) == (
        "12. Miles Davis – Kind of Blue (1959) · Jazz; Modal · tags: late-night · ★5 · fav"
        " · last played 94 days ago"
    )


def test_record_line_sparse():
    assert record_line(3, rec(), NOW) == "3. Unknown Artist – Demo · never played"


def test_record_line_played_today():
    assert record_line(0, rec(days_ago=0), NOW).endswith("played today")


def test_record_from_item_tolerates_bad_metadata():
    item = CollectionItem(
        id=uuid.uuid4(), media_type="vinyl", title="X", metadata_={"year": 0, "genres": None}, tags=None
    )
    r = record_from_item(item, None)
    assert r.year is None
    assert r.genres == []
    assert r.styles == []
    assert r.tags == []


def test_normalize_mood_blank():
    assert normalize_mood("   ") == ""
    assert normalize_mood(None) == ""
    assert normalize_mood("  rainy\n sunday ") == "rainy sunday"


def test_fit_to_budget_drops_recent_first():
    never, old, recent = rec("A", days_ago=None), rec("B", days_ago=200), rec("C", days_ago=1)
    budget = sum(len(record_line(0, r, NOW)) + 1 for r in (never, old))
    assert fit_to_budget([recent, never, old], NOW, budget) == [never, old]


def test_fit_to_budget_keeps_all_when_it_fits():
    records = [rec("A"), rec("B", days_ago=3)]
    assert fit_to_budget(records, NOW) == records


def test_pick_schema_small_pool():
    picks = pick_schema(2)["properties"]["picks"]
    assert picks["minItems"] == 2
    assert picks["maxItems"] == 2
    assert picks["items"]["properties"]["record"]["maximum"] == 1


def test_pick_schema_large_pool():
    picks = pick_schema(100)["properties"]["picks"]
    assert (picks["minItems"], picks["maxItems"]) == (3, 5)


def test_validate_picks_filters():
    pool = [rec("A"), rec("B"), rec("C")]
    raw = {"picks": [
        {"record": 0, "reason": "*Kind of Blue* fits"},
        {"record": 0, "reason": "dup"},
        {"record": 7, "reason": "out of range"},
        {"record": 2, "reason": "ok"},
        {"record": -1, "reason": "negative"},
    ]}
    result = validate_picks(raw, pool)
    assert [r for r, _ in result] == [pool[0], pool[2]]
    assert result[0][1] == "Kind of Blue fits"


def test_validate_picks_caps_at_max():
    pool = [rec(str(i)) for i in range(10)]
    raw = {"picks": [{"record": i, "reason": "r"} for i in range(8)]}
    assert len(validate_picks(raw, pool)) == MAX_PICKS


def test_validate_picks_empty():
    assert validate_picks({"picks": []}, [rec()]) == []
    assert validate_picks({}, [rec()]) == []


def test_fallback_prefers_unplayed():
    never = [rec(f"n{i}") for i in range(5)]
    played = [rec(f"p{i}", days_ago=i + 1) for i in range(25)]
    least_recent = set(r.id for r in never) | set(r.id for r in played[-15:])
    result = fallback_picks(never + played, random.Random(1))
    assert len(result) == 5
    assert len({r.id for r in result}) == 5
    assert {r.id for r in result} <= least_recent


def test_fallback_small_collection():
    records = [rec("A"), rec("B", days_ago=2)]
    assert sorted(r.title for r in fallback_picks(records, random.Random(1))) == ["A", "B"]


def test_build_prompt_surprise_me():
    system, user = build_prompt("", [rec("A")], NOW)
    assert "surprise me" in user
    assert "\n0. " in user or user.startswith("0. ")
    assert "number" in system.lower()


def test_build_prompt_includes_mood():
    _, user = build_prompt("rainy sunday", [rec("A")], NOW)
    assert "rainy sunday" in user


def test_record_from_item_keeps_cover():
    item = CollectionItem(id=uuid.uuid4(), media_type="vinyl", title="X", image_url="https://c/x.jpg")
    assert record_from_item(item, None).image_url == "https://c/x.jpg"

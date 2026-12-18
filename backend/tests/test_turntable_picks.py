import uuid
from datetime import UTC, datetime

from app.models.collection_item import CollectionItem
from app.services.turntable import record_from_item
from app.services.turntable_picks import pack, unpack

NOW = datetime(2026, 12, 18, 21, 0, tzinfo=UTC)


def _vinyl(title, status="owned"):
    return CollectionItem(
        id=uuid.uuid4(), media_type="vinyl", title=title, status=status, metadata_={}, tags=[], is_favorite=False
    )


def _result(items, fallback=False, message=None):
    return {
        "picks": [{"record": record_from_item(i, None), "reason": f"Because {i.title}"} for i in items],
        "fallback": fallback,
        "message": message,
    }


def test_pack_keeps_ids_reasons_and_mood():
    a, b = _vinyl("Aja"), _vinyl("Blue")
    saved = pack(_result([a, b]), "late night", NOW)
    assert saved["mood"] == "late night"
    assert saved["created_at"] == NOW.isoformat()
    assert saved["picks"] == [
        {"item_id": str(a.id), "reason": "Because Aja"},
        {"item_id": str(b.id), "reason": "Because Blue"},
    ]


def test_pack_skips_empty_results():
    assert pack({"picks": [], "fallback": False, "message": "No records on your shelf yet."}, "", NOW) is None


def test_pack_keeps_fallback_message():
    saved = pack(_result([_vinyl("Aja")], fallback=True, message="The AI model is offline."), "", NOW)
    assert saved["fallback"] is True
    assert saved["message"] == "The AI model is offline."


def test_unpack_rebuilds_from_the_shelf_in_saved_order():
    a, b = _vinyl("Aja"), _vinyl("Blue")
    played = datetime(2026, 12, 17, tzinfo=UTC)
    saved = pack(_result([b, a]), "mellow", NOW)
    out = unpack(saved, [(a, played), (b, None)])
    assert [p["record"].title for p in out["picks"]] == ["Blue", "Aja"]
    assert out["picks"][1]["record"].last_played_at == played
    assert out["picks"][0]["reason"] == "Because Blue"
    assert out["mood"] == "mellow"


def test_unpack_drops_records_gone_or_letting_go():
    keep, gone, going = _vinyl("Aja"), _vinyl("Blue"), _vinyl("Rumours")
    saved = pack(_result([keep, gone, going]), "", NOW)
    going.status = "letting_go"
    out = unpack(saved, [(keep, None), (going, None)])
    assert [p["record"].title for p in out["picks"]] == ["Aja"]


def test_unpack_none_when_nothing_left():
    a = _vinyl("Aja")
    saved = pack(_result([a]), "", NOW)
    assert unpack(saved, []) is None
    assert unpack(None, [(a, None)]) is None
    assert unpack({}, [(a, None)]) is None

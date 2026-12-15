from app.scripts.backfill_vinyl_year import plan_item


def test_imported_record_gets_original_year_and_keeps_pressing():
    outcome, new = plan_item({"year": 2009, "decade": "2000s"}, {"master_id": 9, "year": 2009}, 1989)
    assert outcome == "original"
    assert new == {"year": 1989, "pressed_year": 2009, "decade": "1980s", "master_id": 9, "year_source": "master"}


def test_record_with_no_year_gets_original_year():
    outcome, new = plan_item({"label": "X"}, {"master_id": 9, "year": 2012}, 1995)
    assert outcome == "original" and new["year"] == 1995 and new["pressed_year"] == 2012


def test_no_master_falls_back_to_pressing_year_only_when_missing():
    assert plan_item({"label": "X"}, {"year": 1984}, None) == ("pressing", {"label": "X", "year": 1984})
    assert plan_item({"year": 1984}, {"year": 1984}, None) == ("unchanged", None)


def test_failed_lookup_changes_nothing():
    assert plan_item({"label": "X"}, None, None) == ("unchanged", None)


def test_discogs_id_falls_back_to_metadata():
    from app.scripts.backfill_vinyl_year import discogs_id
    assert discogs_id("5", {"external_id": "7"}) == "5"
    assert discogs_id(None, {"external_id": "7"}) == "7"
    assert discogs_id(None, {}) is None

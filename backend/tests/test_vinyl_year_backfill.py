from app.scripts.backfill_vinyl_year import needs_year, with_year


def test_needs_year_only_when_missing_or_zero():
    assert needs_year({})
    assert needs_year({"year": 0})
    assert needs_year({"year": ""})
    assert not needs_year({"year": 1984})


def test_with_year_adds_year_and_keeps_everything_else():
    meta = {"label": "Tamla", "genres": ["Soul"]}
    assert with_year(meta, 1971) == {"label": "Tamla", "genres": ["Soul"], "year": 1971}
    assert meta == {"label": "Tamla", "genres": ["Soul"]}


def test_with_year_ignores_missing_discogs_year():
    assert with_year({"label": "X"}, 0) is None
    assert with_year({"label": "X"}, None) is None

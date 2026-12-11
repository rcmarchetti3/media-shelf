import random
import uuid

from app.models import CollectionItem
from app.services.recommendations import collection_text, pick_seeds


def movie(title, status="watched", tmdb=True):
    return CollectionItem(id=uuid.uuid4(), media_type="movie", title=title, status=status,
                          metadata_={"tmdb_id": 1} if tmdb else {}, tags=[], is_favorite=False)


def test_pick_seeds_only_owned_liked_with_tmdb_id():
    items = [movie("ok"), movie("wish", status="want_to_watch"), movie("quit", status="dropped"),
             movie("no id", tmdb=False), movie("ok2", status=None)]
    seeds = pick_seeds(items, "movie", random.Random(1))
    assert sorted(s.title for s in seeds) == ["ok", "ok2"]


def test_pick_seeds_caps_and_rotates():
    items = [movie(f"m{i}") for i in range(20)]
    a = pick_seeds(items, "movie", random.Random(1))
    b = pick_seeds(items, "movie", random.Random(2))
    assert len(a) == 3
    assert [s.title for s in a] != [s.title for s in b]


def test_pick_seeds_other_type_ignored():
    assert pick_seeds([movie("m")], "show", random.Random(1)) == []


def test_collection_text_joins():
    assert collection_text({"vinyl": "A", "book": "B"}) == "A\n\nB"

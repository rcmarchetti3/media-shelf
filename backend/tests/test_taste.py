import random
import uuid

from app.models import CollectionItem
from app.services.taste import MAX_SUMMARY_CHARS, summarize_type, taste_profile


def item(media_type="vinyl", title="T", status="owned", rating=None, **meta):
    return CollectionItem(
        id=uuid.uuid4(), media_type=media_type, title=title, status=status, rating=rating,
        metadata_=meta, tags=[], is_favorite=False,
    )


def lines(summary):
    return summary.splitlines()


def line_starting(summary, prefix):
    return next((l for l in lines(summary) if l.startswith(prefix)), None)


R = random.Random(1)


def test_counts_owned_and_wanted():
    items = [item(status="owned"), item(status=None), item(status="dropped"), item(status="wishlist")]
    assert lines(summarize_type("vinyl", items, R))[0] == "Vinyl: 3 owned, 1 wanted."


def test_genres_from_list_and_legacy_string():
    items = [item("show", genres=["Drama"]), item("show", genre="Drama, Sci-Fi")]
    assert line_starting(summarize_type("show", items, R), "Genres:") == "Genres: Drama (2), Sci-Fi (1)"


def test_vinyl_styles_line():
    items = [item(styles=["Pop Rap"]), item(styles=["Pop Rap", "Conscious"])]
    assert line_starting(summarize_type("vinyl", items, R), "Styles:") == "Styles: Pop Rap (2), Conscious (1)"


def test_decades():
    items = [item("movie", year=1994), item("movie", release_date="1999-03-31"),
             item("movie", first_air_date="2008-01-20")]
    assert line_starting(summarize_type("movie", items, R), "Decades:") == "Decades: 1990s (2), 2000s (1)"


def test_creators_need_two():
    items = [item(artist="Eminem"), item(artist="Eminem"), item(artist="Nas")]
    summary = summarize_type("vinyl", items, R)
    assert line_starting(summary, "Most-owned artists:") == "Most-owned artists: Eminem (2)"
    assert "Nas" not in summary


def test_loved_and_dropped_and_wants():
    items = [
        item(title="Loved One", rating=5, genres=["Jazz"]),
        item(title="Quit It", status="dropped"),
        item(title="Want It", status="wishlist", rating=5, genres=["Polka"]),
    ]
    summary = summarize_type("vinyl", items, R)
    assert line_starting(summary, "Loved:") == "Loved: Loved One ★5"
    assert line_starting(summary, "Didn't finish:") == "Didn't finish: Quit It"
    assert line_starting(summary, "Wants:") == "Wants: Want It"
    assert "Polka" not in summary


def test_no_empty_lines_for_missing_data():
    items = [item("book", authors=["Blake Crouch"]), item("book", authors=["Blake Crouch"])]
    summary = summarize_type("book", items, R)
    assert line_starting(summary, "Genres:") is None
    assert line_starting(summary, "Decades:") is None
    assert line_starting(summary, "Most-owned authors:") == "Most-owned authors: Blake Crouch (2)"


def test_examples_rotate():
    items = [item(title=f"Album {i}") for i in range(30)] + [item(title="Fave", rating=5)]
    a = line_starting(summarize_type("vinyl", items, random.Random(1)), "Also in the collection:")
    b = line_starting(summarize_type("vinyl", items, random.Random(2)), "Also in the collection:")
    assert a != b
    assert len(a.split(": ", 1)[1].split("; ")) == 6
    assert "Fave" not in a


def test_summary_bounded():
    items = [
        item(title="A very long album title that goes on and on " * 3 + str(i), rating=(i % 5) + 1,
             artist=f"Artist {i % 40}", genres=[f"Genre {i % 30}"], styles=[f"Style {i % 50}"], year=1950 + i % 70,
             status="dropped" if i % 17 == 0 else "owned")
        for i in range(3000)
    ]
    assert len(summarize_type("vinyl", items, R)) <= MAX_SUMMARY_CHARS


def test_taste_profile_keys():
    profile = taste_profile([item("vinyl"), item("book")], R)
    assert set(profile) == {"vinyl", "book"}


def test_letting_go_vinyl():
    items = [
        item(title="Keeper", genres=["Jazz"]),
        item(title="Sell Me", status="letting_go", rating=5, genres=["Disco"]),
    ]
    summary = summarize_type("vinyl", items, R)
    assert lines(summary)[0] == "Vinyl: 2 owned, 0 wanted."
    assert line_starting(summary, "Genres:") == "Genres: Jazz (1)"
    assert line_starting(summary, "Loved:") is None
    assert "Sell Me" not in (line_starting(summary, "Also in the collection:") or "")
    assert line_starting(summary, "Letting go:") == "Letting go: Sell Me"

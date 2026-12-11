from app.models import CollectionItem
from app.services.plays import is_owned_vinyl


def _vinyl(status):
    return CollectionItem(media_type="vinyl", title="Kind of Blue", status=status)


def test_owned_when_status_none():
    assert is_owned_vinyl(_vinyl(None)) is True


def test_owned_when_status_owned():
    assert is_owned_vinyl(_vinyl("owned")) is True


def test_wishlist_not_owned():
    assert is_owned_vinyl(_vinyl("wishlist")) is False


def test_book_not_owned_vinyl():
    assert is_owned_vinyl(CollectionItem(media_type="book", title="Dune", status="owned")) is False

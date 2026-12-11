import asyncio
import uuid

from sqlalchemy.dialects import postgresql

from app.api.v1.collection.service import get_stats


class _Result:
    def scalar(self):
        return 0

    def all(self):
        return []


class CapturingDB:
    def __init__(self):
        self.sql = []

    async def execute(self, query):
        self.sql.append(str(query.compile(dialect=postgresql.dialect(),
                                          compile_kwargs={"literal_binds": True})))
        return _Result()


def test_stats_leave_out_want_list_items():
    # The dashboard plaques link to collection pages, which hide want-list items;
    # the counts must match them
    db = CapturingDB()
    asyncio.run(get_stats(db, uuid.uuid4()))
    assert db.sql, "no queries ran"
    for sql in db.sql:
        assert "NOT IN ('want_to_watch', 'want_to_play', 'wishlist')" in sql
        assert "status IS NULL" in sql

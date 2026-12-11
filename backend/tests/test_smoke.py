def test_play_log_table_name():
    from app.models import PlayLog

    assert PlayLog.__tablename__ == "play_logs"

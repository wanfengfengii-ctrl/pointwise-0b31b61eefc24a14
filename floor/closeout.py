import sqlite3
from dataclasses import asdict

from board.live import assert_no_staging_swap
from exhibits.catalog import Exhibit
from floor.display import read_visible
from floor.sessions import ShowConflict, finish_show, get_active_show, get_closed_record


def close_show(db: sqlite3.Connection, exhibit: Exhibit, show_id: str) -> dict:
    current = get_active_show(db, exhibit.exhibit_id)
    if current is None or current.show_id != show_id:
        raise ShowConflict('show_mismatch')
    assert_no_staging_swap(db, exhibit.exhibit_id, current.show_id)
    record = asdict(read_visible(db, exhibit))
    finish_show(db, show_id, record)
    return record


def read_record(db: sqlite3.Connection, show_id: str) -> dict:
    return get_closed_record(db, show_id)

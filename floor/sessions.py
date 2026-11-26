import json
import sqlite3
from dataclasses import asdict, dataclass


class ShowConflict(Exception):
    pass


@dataclass(frozen=True)
class ShowSession:
    show_id: str
    exhibit_id: str
    device_id: str
    panel: str
    issue_id: int
    mount_id: int


def init_show_schema(db: sqlite3.Connection) -> None:
    db.execute('''CREATE TABLE IF NOT EXISTS shows (
        show_id TEXT PRIMARY KEY,
        exhibit_id TEXT NOT NULL REFERENCES devices(exhibit_id),
        device_id TEXT NOT NULL,
        panel TEXT NOT NULL,
        issue_id INTEGER NOT NULL,
        mount_id INTEGER NOT NULL REFERENCES mount_receipts(mount_id),
        closed_record TEXT,
        FOREIGN KEY (device_id, panel) REFERENCES panels(device_id, panel)
    )''')
    db.execute('''CREATE UNIQUE INDEX IF NOT EXISTS one_active_show_per_exhibit
        ON shows(exhibit_id) WHERE closed_record IS NULL''')


def _session(row: sqlite3.Row) -> ShowSession:
    return ShowSession(row['show_id'], row['exhibit_id'], row['device_id'], row['panel'],
                       row['issue_id'], row['mount_id'])


def get_active_show(db: sqlite3.Connection, exhibit_id: str) -> ShowSession | None:
    row = db.execute('SELECT * FROM shows WHERE exhibit_id = ? AND closed_record IS NULL',
                     (exhibit_id,)).fetchone()
    return _session(row) if row is not None else None


def get_show(db: sqlite3.Connection, show_id: str) -> ShowSession | None:
    row = db.execute('SELECT * FROM shows WHERE show_id = ?', (show_id,)).fetchone()
    return _session(row) if row is not None else None


def start_show(db: sqlite3.Connection, session: ShowSession) -> None:
    db.execute('''INSERT INTO shows (show_id, exhibit_id, device_id, panel, issue_id, mount_id)
        VALUES (:show_id, :exhibit_id, :device_id, :panel, :issue_id, :mount_id)''', asdict(session))


def finish_show(db: sqlite3.Connection, show_id: str, record: dict) -> None:
    cursor = db.execute('UPDATE shows SET closed_record = ? WHERE show_id = ? AND closed_record IS NULL',
                        (json.dumps(record), show_id))
    if cursor.rowcount != 1:
        raise ShowConflict('show_mismatch')


def get_closed_record(db: sqlite3.Connection, show_id: str) -> dict:
    row = db.execute('SELECT closed_record FROM shows WHERE show_id = ?', (show_id,)).fetchone()
    if row is None or row['closed_record'] is None:
        raise LookupError('unknown_close_record')
    return json.loads(row['closed_record'])

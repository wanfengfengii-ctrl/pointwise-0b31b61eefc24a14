import json
import sqlite3
from dataclasses import dataclass


@dataclass(frozen=True)
class DraftRevision:
    exhibit_id: str
    revision: int
    cells: tuple[tuple[str, ...], ...]


def init_revision_schema(db: sqlite3.Connection) -> None:
    db.execute('''CREATE TABLE IF NOT EXISTS drafts (
        exhibit_id TEXT NOT NULL REFERENCES exhibits(exhibit_id),
        revision INTEGER NOT NULL,
        cells TEXT NOT NULL,
        PRIMARY KEY (exhibit_id, revision)
    )''')
    db.execute('''CREATE TABLE IF NOT EXISTS current_drafts (
        exhibit_id TEXT PRIMARY KEY,
        revision INTEGER NOT NULL,
        FOREIGN KEY (exhibit_id, revision) REFERENCES drafts(exhibit_id, revision)
    )''')


def get_current_revision(db: sqlite3.Connection, exhibit_id: str) -> int | None:
    row = db.execute('SELECT revision FROM current_drafts WHERE exhibit_id = ?', (exhibit_id,)).fetchone()
    return row['revision'] if row is not None else None


def get_draft_revision(db: sqlite3.Connection, exhibit_id: str, revision: int) -> DraftRevision:
    row = db.execute('SELECT cells FROM drafts WHERE exhibit_id = ? AND revision = ?',
                     (exhibit_id, revision)).fetchone()
    if row is None:
        raise LookupError('unknown_draft')
    return DraftRevision(exhibit_id, revision, tuple(tuple(line) for line in json.loads(row['cells'])))


def insert_revision(db: sqlite3.Connection, exhibit_id: str, revision: int,
                    cells: tuple[tuple[str, ...], ...]) -> DraftRevision:
    db.execute('INSERT INTO drafts VALUES (?, ?, ?)', (exhibit_id, revision, json.dumps(cells)))
    db.execute('''INSERT INTO current_drafts VALUES (?, ?)
        ON CONFLICT(exhibit_id) DO UPDATE SET revision = excluded.revision''', (exhibit_id, revision))
    return DraftRevision(exhibit_id, revision, cells)

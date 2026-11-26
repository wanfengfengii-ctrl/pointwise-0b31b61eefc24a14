import json
import sqlite3
from dataclasses import asdict, dataclass

from exhibits.layout import LayoutSpec, validate_layout


class ExhibitConflict(Exception):
    pass


@dataclass(frozen=True)
class Exhibit:
    exhibit_id: str
    device_id: str
    layout: LayoutSpec


def init_catalog_schema(db: sqlite3.Connection) -> None:
    db.execute('''CREATE TABLE IF NOT EXISTS exhibits (
        exhibit_id TEXT PRIMARY KEY,
        device_id TEXT NOT NULL UNIQUE,
        layout TEXT NOT NULL
    )''')


def get_exhibit(db: sqlite3.Connection, exhibit_id: str) -> Exhibit:
    row = db.execute('SELECT * FROM exhibits WHERE exhibit_id = ?', (exhibit_id,)).fetchone()
    if row is None:
        raise LookupError('unknown_exhibit')
    return Exhibit(row['exhibit_id'], row['device_id'], LayoutSpec(**json.loads(row['layout'])))


def register_exhibit(db: sqlite3.Connection, exhibit_id: str, device_id: str,
                     rows: int, columns: int, cell_width: int) -> tuple[Exhibit, bool]:
    validate_layout(rows, columns, cell_width)
    candidate = Exhibit(exhibit_id, device_id, LayoutSpec(f'{exhibit_id}:1', rows, columns, cell_width))
    try:
        existing = get_exhibit(db, exhibit_id)
    except LookupError:
        existing = None
    if existing is not None:
        if existing == candidate:
            return existing, False
        raise ExhibitConflict('exhibit_already_registered')
    owner = db.execute('SELECT exhibit_id FROM exhibits WHERE device_id = ?', (device_id,)).fetchone()
    if owner is not None:
        raise ExhibitConflict('device_already_registered')
    db.execute('INSERT INTO exhibits VALUES (?, ?, ?)',
               (exhibit_id, device_id, json.dumps(asdict(candidate.layout))))
    return candidate, True

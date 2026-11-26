import json
import sqlite3
from dataclasses import asdict

from exhibits.catalog import Exhibit
from exhibits.layout import LayoutSpec
from exhibits.mounts import PANEL_NAMES, require_panel_name


def init_device_schema(db: sqlite3.Connection) -> None:
    db.execute('''CREATE TABLE IF NOT EXISTS devices (
        device_id TEXT PRIMARY KEY,
        exhibit_id TEXT NOT NULL UNIQUE,
        layout TEXT NOT NULL,
        selected_panel TEXT CHECK (selected_panel IN ('P', 'Q')),
        selections INTEGER NOT NULL DEFAULT 0
    )''')
    db.execute('''CREATE TABLE IF NOT EXISTS panels (
        device_id TEXT NOT NULL REFERENCES devices(device_id),
        panel TEXT NOT NULL CHECK (panel IN ('P', 'Q')),
        PRIMARY KEY (device_id, panel)
    )''')


def get_device_exhibit(db: sqlite3.Connection, exhibit_id: str) -> Exhibit | None:
    row = db.execute('SELECT * FROM devices WHERE exhibit_id = ?', (exhibit_id,)).fetchone()
    if row is None:
        return None
    return Exhibit(exhibit_id, row['device_id'], LayoutSpec(**json.loads(row['layout'])))


def ensure_device(db: sqlite3.Connection, exhibit: Exhibit) -> None:
    existing = get_device_exhibit(db, exhibit.exhibit_id)
    if existing is not None:
        if existing != exhibit:
            raise ValueError('mount_layout_mismatch')
        return
    if db.execute('SELECT 1 FROM devices WHERE device_id = ?', (exhibit.device_id,)).fetchone():
        raise ValueError('mount_layout_mismatch')
    db.execute('INSERT INTO devices (device_id, exhibit_id, layout) VALUES (?, ?, ?)',
               (exhibit.device_id, exhibit.exhibit_id, json.dumps(asdict(exhibit.layout))))
    db.executemany('INSERT INTO panels VALUES (?, ?)', ((exhibit.device_id, panel) for panel in PANEL_NAMES))


def select_panel(db: sqlite3.Connection, device_id: str, panel: str) -> None:
    require_panel_name(panel)
    cursor = db.execute('UPDATE devices SET selected_panel = ?, selections = selections + 1 WHERE device_id = ?',
                        (panel, device_id))
    if cursor.rowcount != 1:
        raise LookupError('unknown_device')


def selected_panel(db: sqlite3.Connection, device_id: str) -> str | None:
    row = db.execute('SELECT selected_panel FROM devices WHERE device_id = ?', (device_id,)).fetchone()
    return row['selected_panel'] if row is not None else None

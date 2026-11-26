import json
import sqlite3
from dataclasses import dataclass

from board.cells import read_cell_grid
from exhibits.layout import LayoutSpec
from issues.packages import IssuePackage


@dataclass(frozen=True)
class MountReceipt:
    mount_id: int
    exhibit_id: str
    device_id: str
    panel: str
    issue_id: int
    layout_revision: str
    proof_id: int
    draft_revision: int
    cells: tuple[tuple[str, ...], ...]


def init_preparation_schema(db: sqlite3.Connection) -> None:
    db.execute('''CREATE TABLE IF NOT EXISTS mount_receipts (
        mount_id INTEGER PRIMARY KEY,
        exhibit_id TEXT NOT NULL,
        device_id TEXT NOT NULL,
        panel TEXT NOT NULL,
        issue_id INTEGER NOT NULL,
        layout_revision TEXT NOT NULL,
        proof_id INTEGER NOT NULL,
        draft_revision INTEGER NOT NULL,
        cells TEXT NOT NULL,
        FOREIGN KEY (device_id, panel) REFERENCES panels(device_id, panel)
    )''')
    db.execute('''CREATE TABLE IF NOT EXISTS preparations (
        device_id TEXT NOT NULL,
        panel TEXT NOT NULL,
        state TEXT NOT NULL CHECK (state IN ('preparing', 'ready', 'failed')),
        mount_id INTEGER REFERENCES mount_receipts(mount_id),
        error TEXT,
        PRIMARY KEY (device_id, panel),
        FOREIGN KEY (device_id, panel) REFERENCES panels(device_id, panel),
        CHECK ((state = 'ready') = (mount_id IS NOT NULL)),
        CHECK ((state = 'failed') = (error IS NOT NULL))
    )''')


def begin_preparation(db: sqlite3.Connection, device_id: str, panel: str) -> None:
    db.execute('''INSERT INTO preparations VALUES (?, ?, 'preparing', NULL, NULL)
        ON CONFLICT(device_id, panel) DO UPDATE SET state = excluded.state, mount_id = NULL, error = NULL''',
        (device_id, panel))


def mark_ready(db: sqlite3.Connection, panel: str, package: IssuePackage) -> MountReceipt:
    cursor = db.execute('''INSERT INTO mount_receipts
        (exhibit_id, device_id, panel, issue_id, layout_revision, proof_id, draft_revision, cells)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)''',
        (package.exhibit_id, package.device_id, panel, package.issue_id, package.layout.revision,
         package.proof_id, package.draft_revision, json.dumps(package.cells)))
    mount_id = cursor.lastrowid
    db.execute('''UPDATE preparations SET state = 'ready', mount_id = ?, error = NULL
        WHERE device_id = ? AND panel = ?''', (mount_id, package.device_id, panel))
    return MountReceipt(mount_id, package.exhibit_id, package.device_id, panel, package.issue_id,
                        package.layout.revision, package.proof_id, package.draft_revision, package.cells)


def mark_failed(db: sqlite3.Connection, device_id: str, panel: str, error: str) -> None:
    db.execute('''UPDATE preparations SET state = 'failed', mount_id = NULL, error = ?
        WHERE device_id = ? AND panel = ?''', (error, device_id, panel))


def get_mount_receipt(db: sqlite3.Connection, mount_id: int) -> MountReceipt:
    row = db.execute('SELECT * FROM mount_receipts WHERE mount_id = ?', (mount_id,)).fetchone()
    if row is None:
        raise LookupError('unknown_mount_receipt')
    data = dict(row)
    data['cells'] = tuple(tuple(line) for line in json.loads(data['cells']))
    return MountReceipt(**data)


def get_ready_receipt(db: sqlite3.Connection, device_id: str, panel: str) -> MountReceipt | None:
    row = db.execute('''SELECT mount_id FROM preparations
        WHERE device_id = ? AND panel = ? AND state = 'ready' ''', (device_id, panel)).fetchone()
    return get_mount_receipt(db, row['mount_id']) if row is not None else None


def read_panel(db: sqlite3.Connection, device_id: str, panel: str, layout: LayoutSpec):
    return read_cell_grid(db, device_id, panel, layout)


def verify_ready_panel(db: sqlite3.Connection, device_id: str, panel: str,
                       layout: LayoutSpec) -> MountReceipt | None:
    receipt = get_ready_receipt(db, device_id, panel)
    if (receipt is None or receipt.layout_revision != layout.revision
            or read_panel(db, device_id, panel, layout) != receipt.cells):
        return None
    return receipt

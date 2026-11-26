import json
import sqlite3
from dataclasses import asdict

from board.cells import write_cell
from board.device import select_panel, selected_panel
from board.readback import begin_preparation, mark_ready, read_panel, verify_ready_panel
from exhibits.catalog import Exhibit
from exhibits.mounts import PANEL_NAMES
from floor.sessions import ShowConflict, get_active_show
from issues.packages import IssuePackage, decode_package


class LiveSwapConflict(ShowConflict):
    """The board is authoritative and rejects a live-swap transition."""


class LiveSwapNotFound(LookupError):
    pass


def init_live_swap_schema(db: sqlite3.Connection) -> None:
    db.execute('''CREATE TABLE IF NOT EXISTS live_swaps (
        exhibit_id TEXT NOT NULL,
        swap_id TEXT NOT NULL,
        show_id TEXT NOT NULL,
        issue_id INTEGER NOT NULL,
        panel TEXT NOT NULL CHECK (panel IN ('P', 'Q')),
        state TEXT NOT NULL CHECK (state IN ('staging', 'visible', 'discarded')),
        package TEXT NOT NULL,
        mount_id INTEGER,
        PRIMARY KEY (exhibit_id, swap_id)
    )''')
    # Only an unfinished swap occupies the unselected physical face.
    db.execute('''CREATE UNIQUE INDEX IF NOT EXISTS one_staging_live_swap_per_panel
        ON live_swaps(exhibit_id, panel) WHERE state = 'staging' ''')
    db.execute('''CREATE TABLE IF NOT EXISTS live_swap_receipts (
        seq INTEGER PRIMARY KEY AUTOINCREMENT,
        exhibit_id TEXT NOT NULL,
        swap_id TEXT NOT NULL,
        action_key TEXT NOT NULL,
        action TEXT NOT NULL,
        state_after TEXT NOT NULL,
        row_number INTEGER,
        column_number INTEGER,
        mount_id INTEGER,
        receipt TEXT NOT NULL,
        UNIQUE (exhibit_id, swap_id, action_key)
    )''')


def action_key(action: str, row: int | None = None, column: int | None = None) -> str:
    if action == 'write':
        return f'write:{row}:{column}'
    return action


def _stored_response(db: sqlite3.Connection, exhibit_id: str, swap_id: str, key: str):
    row = db.execute('''SELECT state_after, receipt FROM live_swap_receipts
        WHERE exhibit_id = ? AND swap_id = ? AND action_key = ?''',
                     (exhibit_id, swap_id, key)).fetchone()
    if row is None:
        return None
    return {
        'swap_id': swap_id,
        'state': row['state_after'],
        'receipt': json.loads(row['receipt']),
    }


def _insert_receipt(db: sqlite3.Connection, exhibit_id: str, swap_id: str, key: str,
                    state_after: str, receipt: dict, *, row: int | None = None,
                    column: int | None = None, mount_id: int | None = None) -> dict:
    db.execute('''INSERT OR IGNORE INTO live_swap_receipts
        (exhibit_id, swap_id, action_key, action, state_after, row_number,
         column_number, mount_id, receipt)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)''',
               (exhibit_id, swap_id, key, receipt['action'], state_after, row, column,
                mount_id, json.dumps(receipt, separators=(',', ':'))))
    stored = _stored_response(db, exhibit_id, swap_id, key)
    assert stored is not None
    return stored


def get_swap_row(db: sqlite3.Connection, exhibit_id: str, swap_id: str) -> sqlite3.Row:
    row = db.execute('SELECT * FROM live_swaps WHERE exhibit_id = ? AND swap_id = ?',
                     (exhibit_id, swap_id)).fetchone()
    if row is None:
        raise LiveSwapNotFound('unknown_live_swap')
    return row


def _package(row: sqlite3.Row) -> IssuePackage:
    value = json.loads(row['package'])
    return decode_package(value)


def _common_receipt(row: sqlite3.Row, action: str) -> dict:
    return {
        'action': action,
        'show_id': row['show_id'],
        'issue_id': row['issue_id'],
        'panel': row['panel'],
    }


def _other_panel(panel: str) -> str:
    return next(name for name in PANEL_NAMES if name != panel)


def begin_swap(db: sqlite3.Connection, exhibit: Exhibit, swap_id: str,
               show_id: str, package: IssuePackage) -> dict:
    existing = db.execute('SELECT * FROM live_swaps WHERE exhibit_id = ? AND swap_id = ?',
                          (exhibit.exhibit_id, swap_id)).fetchone()
    if existing is not None:
        if existing['show_id'] != show_id or existing['issue_id'] != package.issue_id:
            raise LiveSwapConflict('live_swap_parameter_conflict')
        stored = _stored_response(db, exhibit.exhibit_id, swap_id, action_key('begin'))
        if stored is not None:
            return stored
        # Defensive repair for a partially written old database.
        receipt = _common_receipt(existing, 'begin')
        return _insert_receipt(db, exhibit.exhibit_id, swap_id, 'begin', 'staging', receipt)

    active = get_active_show(db, exhibit.exhibit_id)
    if active is None or active.show_id != show_id:
        raise LiveSwapConflict('show_mismatch')

    selected = selected_panel(db, exhibit.device_id)
    if selected is None:
        selected = active.panel
    # A completed live flip intentionally changes the currently selected face
    # while the original opening receipt remains unchanged.
    panel = _other_panel(selected)

    busy = db.execute('''SELECT swap_id FROM live_swaps
        WHERE exhibit_id = ? AND panel = ? AND state = 'staging' LIMIT 1''',
                      (exhibit.exhibit_id, panel)).fetchone()
    if busy is not None:
        raise LiveSwapConflict('live_swap_panel_busy')

    encoded_package = json.dumps(asdict(package), separators=(',', ':'))
    db.execute('''INSERT INTO live_swaps
        (exhibit_id, swap_id, show_id, issue_id, panel, state, package)
        VALUES (?, ?, ?, ?, ?, 'staging', ?)''',
               (exhibit.exhibit_id, swap_id, show_id, package.issue_id, panel, encoded_package))
    row = get_swap_row(db, exhibit.exhibit_id, swap_id)
    receipt = _common_receipt(row, 'begin')
    return _insert_receipt(db, exhibit.exhibit_id, swap_id, 'begin', 'staging', receipt)


def write_cell_action(db: sqlite3.Connection, exhibit: Exhibit, swap_id: str,
                      row_number: int, column_number: int, *, fault_for=None) -> dict:
    key = action_key('write', row_number, column_number)
    stored = _stored_response(db, exhibit.exhibit_id, swap_id, key)
    if stored is not None:
        return stored

    row = get_swap_row(db, exhibit.exhibit_id, swap_id)
    if row['state'] != 'staging':
        raise LiveSwapConflict('live_swap_not_staging')

    if not (1 <= row_number <= exhibit.layout.rows and
            1 <= column_number <= exhibit.layout.columns):
        raise ValueError('invalid_coordinate')

    package = _package(row)
    text = package.cells[row_number - 1][column_number - 1]
    fault = fault_for(exhibit.device_id, row['panel'], row_number, column_number) if fault_for else None
    write_cell(db, exhibit.device_id, row['panel'], row_number, column_number, text, fault=fault)

    receipt = _common_receipt(row, 'write')
    receipt.update({'row': row_number, 'column': column_number})
    return _insert_receipt(db, exhibit.exhibit_id, swap_id, key, 'staging', receipt,
                           row=row_number, column=column_number)


def _all_cells_written(db: sqlite3.Connection, row: sqlite3.Row, package: IssuePackage) -> bool:
    expected = package.layout.rows * package.layout.columns
    actual = db.execute('''SELECT COUNT(*) AS count FROM live_swap_receipts
        WHERE exhibit_id = ? AND swap_id = ? AND action = 'write' ''',
                        (row['exhibit_id'], row['swap_id'])).fetchone()['count']
    return actual == expected


def flip_swap(db: sqlite3.Connection, exhibit: Exhibit, swap_id: str) -> dict:
    stored = _stored_response(db, exhibit.exhibit_id, swap_id, action_key('flip'))
    if stored is not None:
        return stored

    row = get_swap_row(db, exhibit.exhibit_id, swap_id)
    if row['state'] == 'discarded':
        raise LiveSwapConflict('live_swap_discarded')
    if row['state'] != 'staging':
        raise LiveSwapConflict('live_swap_not_staging')

    package = _package(row)
    if not _all_cells_written(db, row, package):
        raise LiveSwapConflict('live_swap_cells_incomplete')

    actual_cells = read_panel(db, exhibit.device_id, row['panel'], exhibit.layout)
    if actual_cells != package.cells:
        raise LiveSwapConflict('live_swap_readback_mismatch')

    ready_receipt = verify_ready_panel(db, exhibit.device_id, row['panel'], exhibit.layout)
    if ready_receipt is not None and ready_receipt.issue_id == package.issue_id:
        mount_receipt = ready_receipt
    else:
        # The verified live draft has no current matching preparation receipt.
        begin_preparation(db, exhibit.device_id, row['panel'])
        mount_receipt = mark_ready(db, row['panel'], package)
    select_panel(db, exhibit.device_id, row['panel'])
    actual_selected = selected_panel(db, exhibit.device_id)
    if actual_selected != row['panel']:
        raise LiveSwapConflict('panel_selection_failed')

    db.execute('UPDATE live_swaps SET state = ?, mount_id = ? WHERE exhibit_id = ? AND swap_id = ?',
               ('visible', mount_receipt.mount_id, exhibit.exhibit_id, swap_id))
    row = get_swap_row(db, exhibit.exhibit_id, swap_id)
    receipt = _common_receipt(row, 'flip')
    receipt['mount_id'] = mount_receipt.mount_id
    return _insert_receipt(db, exhibit.exhibit_id, swap_id, 'flip', 'visible', receipt,
                           mount_id=mount_receipt.mount_id)


def discard_swap(db: sqlite3.Connection, exhibit: Exhibit, swap_id: str) -> dict:
    stored = _stored_response(db, exhibit.exhibit_id, swap_id, action_key('discard'))
    if stored is not None:
        return stored

    row = get_swap_row(db, exhibit.exhibit_id, swap_id)
    if row['state'] == 'visible':
        raise LiveSwapConflict('live_swap_visible')
    if row['state'] != 'staging':
        raise LiveSwapConflict('live_swap_not_staging')

    db.execute("UPDATE live_swaps SET state = 'discarded' WHERE exhibit_id = ? AND swap_id = ?",
               (exhibit.exhibit_id, swap_id))
    row = get_swap_row(db, exhibit.exhibit_id, swap_id)
    receipt = _common_receipt(row, 'discard')
    return _insert_receipt(db, exhibit.exhibit_id, swap_id, 'discard', 'discarded', receipt)


def swap_view(db: sqlite3.Connection, exhibit_id: str, swap_id: str) -> dict:
    row = get_swap_row(db, exhibit_id, swap_id)
    receipt_rows = db.execute('''SELECT receipt FROM live_swap_receipts
        WHERE exhibit_id = ? AND swap_id = ? ORDER BY seq''',
                              (exhibit_id, swap_id)).fetchall()
    return {
        'swap_id': swap_id,
        'state': row['state'],
        'panel': row['panel'],
        'show_id': row['show_id'],
        'issue_id': row['issue_id'],
        'receipts': [json.loads(item['receipt']) for item in receipt_rows],
    }


def assert_no_staging_swap(db: sqlite3.Connection, exhibit_id: str, show_id: str) -> None:
    row = db.execute('''SELECT 1 FROM live_swaps
        WHERE exhibit_id = ? AND show_id = ? AND state = 'staging' LIMIT 1''',
                     (exhibit_id, show_id)).fetchone()
    if row is not None:
        raise LiveSwapConflict('live_swap_in_progress')

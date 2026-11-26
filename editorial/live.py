import json
import sqlite3


class LiveSwapParameterConflict(Exception):
    pass


def init_live_swap_schema(db: sqlite3.Connection) -> None:
    db.execute('''CREATE TABLE IF NOT EXISTS editorial_live_swap_orders (
        exhibit_id TEXT NOT NULL,
        swap_id TEXT NOT NULL,
        show_id TEXT NOT NULL,
        issue_id INTEGER NOT NULL,
        panel TEXT,
        status TEXT NOT NULL,
        PRIMARY KEY (exhibit_id, swap_id)
    )''')
    db.execute('''CREATE TABLE IF NOT EXISTS editorial_live_swap_receipts (
        seq INTEGER PRIMARY KEY AUTOINCREMENT,
        exhibit_id TEXT NOT NULL,
        swap_id TEXT NOT NULL,
        action_key TEXT NOT NULL,
        state_after TEXT NOT NULL,
        receipt TEXT NOT NULL,
        UNIQUE (exhibit_id, swap_id, action_key)
    )''')


def get_order(db: sqlite3.Connection, exhibit_id: str, swap_id: str) -> sqlite3.Row | None:
    return db.execute('SELECT * FROM editorial_live_swap_orders WHERE exhibit_id = ? AND swap_id = ?',
                      (exhibit_id, swap_id)).fetchone()


def create_order(db: sqlite3.Connection, exhibit_id: str, swap_id: str,
                 show_id: str, issue_id: int) -> sqlite3.Row:
    existing = get_order(db, exhibit_id, swap_id)
    if existing is not None:
        if existing['show_id'] != show_id or existing['issue_id'] != issue_id:
            raise LiveSwapParameterConflict('live_swap_parameter_conflict')
        return existing
    db.execute('''INSERT INTO editorial_live_swap_orders
        (exhibit_id, swap_id, show_id, issue_id, panel, status)
        VALUES (?, ?, ?, ?, NULL, 'pending')''',
               (exhibit_id, swap_id, show_id, issue_id))
    return get_order(db, exhibit_id, swap_id)


def receipt_key(receipt: dict) -> str:
    action = receipt['action']
    if action == 'write':
        return f"write:{receipt['row']}:{receipt['column']}"
    if action not in ('begin', 'flip', 'discard'):
        raise ValueError('invalid_receipt_action')
    return action


def _envelope(swap_id: str, state: str, receipt: dict) -> dict:
    return {'swap_id': swap_id, 'state': state, 'receipt': receipt}


def get_stored_action(db: sqlite3.Connection, exhibit_id: str, swap_id: str,
                      key: str) -> dict | None:
    row = db.execute('''SELECT state_after, receipt FROM editorial_live_swap_receipts
        WHERE exhibit_id = ? AND swap_id = ? AND action_key = ?''',
                     (exhibit_id, swap_id, key)).fetchone()
    if row is None:
        return None
    return _envelope(swap_id, row['state_after'], json.loads(row['receipt']))


def store_action(db: sqlite3.Connection, exhibit_id: str, swap_id: str,
                 state: str, receipt: dict) -> dict:
    key = receipt_key(receipt)
    db.execute('''INSERT OR IGNORE INTO editorial_live_swap_receipts
        (exhibit_id, swap_id, action_key, state_after, receipt)
        VALUES (?, ?, ?, ?, ?)''',
               (exhibit_id, swap_id, key, state,
                json.dumps(receipt, separators=(',', ':'))))
    row = db.execute('''SELECT state_after, receipt FROM editorial_live_swap_receipts
        WHERE exhibit_id = ? AND swap_id = ? AND action_key = ?''',
                     (exhibit_id, swap_id, key)).fetchone()
    assert row is not None
    envelope = _envelope(swap_id, row['state_after'], json.loads(row['receipt']))

    panel = receipt.get('panel')
    if key == 'begin':
        db.execute('''UPDATE editorial_live_swap_orders
            SET panel = COALESCE(?, panel),
                status = CASE WHEN status = 'pending' THEN ? ELSE status END
            WHERE exhibit_id = ? AND swap_id = ?''',
                   (panel, state, exhibit_id, swap_id))
    elif key in ('flip', 'discard'):
        db.execute('''UPDATE editorial_live_swap_orders SET status = ?, panel = COALESCE(?, panel)
            WHERE exhibit_id = ? AND swap_id = ?''',
                   (state, panel, exhibit_id, swap_id))
    elif state == 'staging':
        db.execute('''UPDATE editorial_live_swap_orders
            SET status = 'staging', panel = COALESCE(?, panel)
            WHERE exhibit_id = ? AND swap_id = ? AND status = 'pending' ''',
                   (panel, exhibit_id, swap_id))
    return envelope


def save_board_result(db: sqlite3.Connection, exhibit_id: str, swap_id: str,
                      body: dict) -> dict:
    state = body['state']
    receipt = body['receipt']
    if body.get('swap_id') != swap_id or not isinstance(receipt, dict):
        raise ValueError('invalid_board_result')
    return store_action(db, exhibit_id, swap_id, state, receipt)


def local_view(db: sqlite3.Connection, exhibit_id: str, swap_id: str) -> dict:
    order = get_order(db, exhibit_id, swap_id)
    if order is None:
        raise LookupError('unknown_live_swap')
    rows = db.execute('''SELECT receipt FROM editorial_live_swap_receipts
        WHERE exhibit_id = ? AND swap_id = ? ORDER BY seq''',
                      (exhibit_id, swap_id)).fetchall()
    return {
        'swap_id': swap_id,
        'state': order['status'],
        'receipts': [json.loads(row['receipt']) for row in rows],
    }


def _state_for_receipt(receipt: dict) -> str:
    action = receipt.get('action')
    if action in ('begin', 'write'):
        return 'staging'
    if action == 'flip':
        return 'visible'
    if action == 'discard':
        return 'discarded'
    raise ValueError('invalid_receipt_action')


def apply_board_view(db: sqlite3.Connection, exhibit_id: str, swap_id: str,
                     view: dict) -> dict:
    if view.get('swap_id') != swap_id:
        raise ValueError('invalid_board_view')
    state = view.get('state')
    if state not in ('staging', 'visible', 'discarded'):
        raise ValueError('invalid_board_state')
    receipts = view.get('receipts')
    if not isinstance(receipts, list):
        raise ValueError('invalid_board_receipts')

    panel = view.get('panel')
    for receipt in receipts:
        if not isinstance(receipt, dict):
            raise ValueError('invalid_board_receipt')
        key = receipt_key(receipt)
        existing = get_stored_action(db, exhibit_id, swap_id, key)
        if existing is None:
            store_action(db, exhibit_id, swap_id, _state_for_receipt(receipt), receipt)

    db.execute('''UPDATE editorial_live_swap_orders
        SET status = ?, panel = COALESCE(?, panel)
        WHERE exhibit_id = ? AND swap_id = ?''',
               (state, panel, exhibit_id, swap_id))
    return local_view(db, exhibit_id, swap_id)

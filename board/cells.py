import sqlite3

from exhibits.layout import LayoutSpec


class DeviceWriteError(OSError):
    def __init__(self, row: int, column: int):
        super().__init__('device_write_failed')
        self.row = row
        self.column = column


def init_cell_schema(db: sqlite3.Connection) -> None:
    db.execute('''CREATE TABLE IF NOT EXISTS physical_cells (
        device_id TEXT NOT NULL,
        panel TEXT NOT NULL,
        row_number INTEGER NOT NULL,
        column_number INTEGER NOT NULL,
        text TEXT NOT NULL,
        writes INTEGER NOT NULL,
        PRIMARY KEY (device_id, panel, row_number, column_number),
        FOREIGN KEY (device_id, panel) REFERENCES panels(device_id, panel)
    )''')


def write_cell(db: sqlite3.Connection, device_id: str, panel: str, row: int, column: int,
               text: str, *, fault: str | None = None) -> None:
    if fault == 'fail':
        raise DeviceWriteError(row, column)
    if fault == 'skip':
        return
    if fault is not None:
        raise ValueError('invalid_device_fault')
    db.execute('''INSERT INTO physical_cells VALUES (?, ?, ?, ?, ?, 1)
        ON CONFLICT(device_id, panel, row_number, column_number) DO UPDATE
        SET text = excluded.text, writes = physical_cells.writes + 1''',
        (device_id, panel, row, column, text))


def read_cell_grid(db: sqlite3.Connection, device_id: str, panel: str,
                   layout: LayoutSpec) -> tuple[tuple[str | None, ...], ...]:
    rows = db.execute('''SELECT row_number, column_number, text FROM physical_cells
        WHERE device_id = ? AND panel = ?''', (device_id, panel))
    actual = {(row['row_number'], row['column_number']): row['text'] for row in rows}
    return tuple(tuple(actual.get((row, column)) for column in range(1, layout.columns + 1))
                 for row in range(1, layout.rows + 1))

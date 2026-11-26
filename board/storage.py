import sqlite3
from contextlib import closing, contextmanager
from pathlib import Path

from board.cells import init_cell_schema
from board.device import init_device_schema
from board.live import init_live_swap_schema
from board.readback import init_preparation_schema
from floor.sessions import init_show_schema


class BoardStore:
    def __init__(self, path: str | Path, *, fault_for=None):
        self.path = path
        self.fault_for = fault_for

    def initialize(self) -> None:
        with self.write_transaction() as db:
            init_device_schema(db)
            init_cell_schema(db)
            init_preparation_schema(db)
            init_show_schema(db)
            init_live_swap_schema(db)

    @contextmanager
    def _transaction(self, *, write: bool):
        with closing(sqlite3.connect(self.path, timeout=5)) as db, db:
            db.row_factory = sqlite3.Row
            db.execute('PRAGMA foreign_keys = ON')
            if not write:
                db.execute('PRAGMA query_only = ON')
            db.execute('BEGIN IMMEDIATE' if write else 'BEGIN')
            yield db

    def write_transaction(self):
        return self._transaction(write=True)

    def read_snapshot(self):
        return self._transaction(write=False)

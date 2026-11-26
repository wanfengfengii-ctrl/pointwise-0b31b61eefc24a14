import sqlite3
from contextlib import closing, contextmanager
from pathlib import Path

from editorial.live import init_live_swap_schema
from editorial.proofs import init_proof_schema
from editorial.revisions import init_revision_schema
from exhibits.catalog import init_catalog_schema
from issues.signatures import init_issue_schema


class EditorialStore:
    def __init__(self, path: str | Path):
        self.path = path

    def initialize(self) -> None:
        with self.transaction() as db:
            init_catalog_schema(db)
            init_revision_schema(db)
            init_proof_schema(db)
            init_issue_schema(db)
            init_live_swap_schema(db)

    @contextmanager
    def transaction(self, *, write: bool = True):
        with closing(sqlite3.connect(self.path, timeout=5)) as db, db:
            db.row_factory = sqlite3.Row
            db.execute('PRAGMA foreign_keys = ON')
            if not write:
                db.execute('PRAGMA query_only = ON')
            db.execute('BEGIN IMMEDIATE' if write else 'BEGIN')
            yield db

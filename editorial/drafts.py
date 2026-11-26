import sqlite3

from editorial.revisions import DraftRevision, get_current_revision, insert_revision
from exhibits.catalog import get_exhibit


class DraftConflict(Exception):
    def __init__(self, current_revision: int | None):
        super().__init__('draft_revision_conflict')
        self.current_revision = current_revision


def validate_draft_cells(value: object) -> tuple[tuple[str, ...], ...]:
    if not isinstance(value, list):
        raise ValueError('invalid_draft_cells')
    for row in value:
        if not isinstance(row, list) or any(not isinstance(cell, str) for cell in row):
            raise ValueError('invalid_draft_cells')
    return tuple(tuple(row) for row in value)


def save_draft(db: sqlite3.Connection, exhibit_id: str, expected_revision: int | None,
               cells: object) -> DraftRevision:
    get_exhibit(db, exhibit_id)
    current = get_current_revision(db, exhibit_id)
    if current != expected_revision:
        raise DraftConflict(current)
    grid = validate_draft_cells(cells)
    return insert_revision(db, exhibit_id, (current or 0) + 1, grid)

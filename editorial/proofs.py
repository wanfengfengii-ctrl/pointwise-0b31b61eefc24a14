import json
import sqlite3
from dataclasses import dataclass
from string import ascii_letters, digits
from types import MappingProxyType

from editorial.revisions import get_draft_revision
from exhibits.catalog import get_exhibit
from exhibits.layout import LayoutSpec

CHAR_WIDTHS = MappingProxyType({
    **dict.fromkeys(ascii_letters + digits + ' ', 1),
    **dict.fromkeys('甲乙丙丁戊己竹编陶印', 2),
})


class ProofError(ValueError):
    def __init__(self, error: str, row: int, column: int, **details):
        super().__init__(error)
        self.details = dict(row=row, column=column, **details)


@dataclass(frozen=True)
class Proof:
    proof_id: int
    exhibit_id: str
    draft_revision: int
    layout_revision: str
    cells: tuple[tuple[str, ...], ...]
    widths: tuple[tuple[int, ...], ...]


def measure_grid(layout: LayoutSpec, cells: tuple[tuple[str, ...], ...]) -> tuple[tuple[int, ...], ...]:
    result = []
    for row, line in enumerate(cells, 1):
        if row > layout.rows:
            raise ProofError('row_count', row, 1, limit=layout.rows)
        if len(line) != layout.columns:
            raise ProofError('column_count', row, min(len(line), layout.columns) + 1,
                             limit=layout.columns)
        widths = []
        for column, text in enumerate(line, 1):
            width = 0
            for index, character in enumerate(text, 1):
                unit = CHAR_WIDTHS.get(character)
                if unit is None:
                    raise ProofError('unknown_character', row, column, character_index=index, character=character)
                width += unit
            if width > layout.cell_width:
                raise ProofError('cell_too_wide', row, column, width=width, limit=layout.cell_width)
            widths.append(width)
        result.append(tuple(widths))
    if len(cells) < layout.rows:
        raise ProofError('row_count', len(cells) + 1, 1, limit=layout.rows)
    return tuple(result)


def init_proof_schema(db: sqlite3.Connection) -> None:
    db.execute('''CREATE TABLE IF NOT EXISTS proofs (
        proof_id INTEGER PRIMARY KEY,
        exhibit_id TEXT NOT NULL,
        draft_revision INTEGER NOT NULL,
        layout_revision TEXT NOT NULL,
        cells TEXT NOT NULL,
        widths TEXT NOT NULL,
        FOREIGN KEY (exhibit_id, draft_revision) REFERENCES drafts(exhibit_id, revision)
    )''')


def create_proof(db: sqlite3.Connection, exhibit_id: str, draft_revision: int) -> Proof:
    layout = get_exhibit(db, exhibit_id).layout
    cells = get_draft_revision(db, exhibit_id, draft_revision).cells
    widths = measure_grid(layout, cells)
    cursor = db.execute('''INSERT INTO proofs (exhibit_id, draft_revision, layout_revision, cells, widths)
        VALUES (?, ?, ?, ?, ?)''', (exhibit_id, draft_revision, layout.revision, json.dumps(cells), json.dumps(widths)))
    return Proof(cursor.lastrowid, exhibit_id, draft_revision, layout.revision, cells, widths)


def get_proof(db: sqlite3.Connection, proof_id: int) -> Proof:
    row = db.execute('SELECT * FROM proofs WHERE proof_id = ?', (proof_id,)).fetchone()
    if row is None:
        raise LookupError('unknown_proof')
    cells = tuple(tuple(line) for line in json.loads(row['cells']))
    widths = tuple(tuple(line) for line in json.loads(row['widths']))
    return Proof(row['proof_id'], row['exhibit_id'], row['draft_revision'], row['layout_revision'], cells, widths)

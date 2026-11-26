import json
import sqlite3
from dataclasses import asdict

from issues.eligibility import require_current_proof
from issues.packages import IssuePackage, decode_package


def init_issue_schema(db: sqlite3.Connection) -> None:
    db.execute('''CREATE TABLE IF NOT EXISTS issues (
        issue_id INTEGER PRIMARY KEY,
        exhibit_id TEXT NOT NULL REFERENCES exhibits(exhibit_id),
        device_id TEXT NOT NULL,
        layout TEXT NOT NULL,
        proof_id INTEGER NOT NULL REFERENCES proofs(proof_id),
        draft_revision INTEGER NOT NULL,
        cells TEXT NOT NULL
    )''')


def issue_proof(db: sqlite3.Connection, exhibit_id: str, proof_id: int) -> IssuePackage:
    exhibit, proof = require_current_proof(db, exhibit_id, proof_id)
    cursor = db.execute('''INSERT INTO issues (exhibit_id, device_id, layout, proof_id, draft_revision, cells)
        VALUES (?, ?, ?, ?, ?, ?)''', (exhibit_id, exhibit.device_id, json.dumps(asdict(exhibit.layout)),
                                     proof_id, proof.draft_revision, json.dumps(proof.cells)))
    return IssuePackage(cursor.lastrowid, exhibit_id, exhibit.device_id, exhibit.layout,
                        proof_id, proof.draft_revision, proof.cells)


def get_issue_package(db: sqlite3.Connection, issue_id: int) -> IssuePackage:
    row = db.execute('SELECT * FROM issues WHERE issue_id = ?', (issue_id,)).fetchone()
    if row is None:
        raise LookupError('unknown_issue')
    value = dict(row)
    value['layout'] = json.loads(value['layout'])
    value['cells'] = json.loads(value['cells'])
    return decode_package(value)

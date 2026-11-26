import sqlite3

from editorial.proofs import Proof, get_proof
from editorial.revisions import get_current_revision
from exhibits.catalog import Exhibit, get_exhibit


class StaleProof(Exception):
    pass


def require_current_proof(db: sqlite3.Connection, exhibit_id: str, proof_id: int) -> tuple[Exhibit, Proof]:
    exhibit = get_exhibit(db, exhibit_id)
    proof = get_proof(db, proof_id)
    if proof.exhibit_id != exhibit_id:
        raise LookupError('unknown_proof')
    if (proof.draft_revision != get_current_revision(db, exhibit_id)
            or proof.layout_revision != exhibit.layout.revision):
        raise StaleProof('stale_proof')
    return exhibit, proof

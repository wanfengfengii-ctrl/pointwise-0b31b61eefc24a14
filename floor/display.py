import sqlite3
from dataclasses import dataclass

from board.device import selected_panel
from board.readback import get_ready_receipt, read_panel
from exhibits.catalog import Exhibit
from floor.sessions import ShowConflict, get_active_show


@dataclass(frozen=True)
class VisibleSign:
    show_id: str
    exhibit_id: str
    device_id: str
    panel: str
    issue_id: int
    mount_id: int
    cells: tuple[tuple[str | None, ...], ...]


def read_visible(db: sqlite3.Connection, exhibit: Exhibit) -> VisibleSign:
    session = get_active_show(db, exhibit.exhibit_id)
    if session is None:
        raise ShowConflict('exhibit_closed')
    actual = selected_panel(db, session.device_id)
    receipt = get_ready_receipt(db, session.device_id, actual)
    if receipt is None:
        raise ShowConflict('selected_panel_without_receipt')
    cells = read_panel(db, session.device_id, actual, exhibit.layout)
    return VisibleSign(session.show_id, exhibit.exhibit_id, session.device_id, actual,
                       receipt.issue_id, receipt.mount_id, cells)

import sqlite3
from dataclasses import dataclass

from board.device import select_panel, selected_panel
from board.readback import verify_ready_panel
from exhibits.catalog import Exhibit
from exhibits.mounts import require_panel_name
from floor.sessions import ShowConflict, ShowSession, get_active_show, get_show, start_show


@dataclass(frozen=True)
class OpenReceipt:
    show_id: str
    exhibit_id: str
    device_id: str
    panel: str
    issue_id: int
    mount_id: int

    @classmethod
    def from_session(cls, session: ShowSession):
        return cls(session.show_id, session.exhibit_id, session.device_id, session.panel,
                   session.issue_id, session.mount_id)


def open_show(db: sqlite3.Connection, exhibit: Exhibit, show_id: str, panel: str) -> OpenReceipt:
    require_panel_name(panel)
    if get_active_show(db, exhibit.exhibit_id) is not None:
        raise ShowConflict('show_already_open')
    if get_show(db, show_id) is not None:
        raise ShowConflict('show_id_already_used')
    receipt = verify_ready_panel(db, exhibit.device_id, panel, exhibit.layout)
    if receipt is None:
        raise ShowConflict('panel_not_verified')
    select_panel(db, exhibit.device_id, panel)
    actual = selected_panel(db, exhibit.device_id)
    if actual != panel:
        raise ShowConflict('panel_selection_failed')
    session = ShowSession(show_id, exhibit.exhibit_id, exhibit.device_id, actual,
                          receipt.issue_id, receipt.mount_id)
    start_show(db, session)
    return OpenReceipt.from_session(session)

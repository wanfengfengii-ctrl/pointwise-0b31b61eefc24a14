import sqlite3
from dataclasses import asdict, dataclass
from typing import Callable

from board.cells import DeviceWriteError, write_cell
from board.device import ensure_device
from board.readback import begin_preparation, mark_failed, mark_ready, read_panel
from exhibits.catalog import Exhibit
from exhibits.mounts import require_mount_compatible, require_panel_name
from floor.sessions import ShowConflict, get_active_show
from issues.packages import IssuePackage


@dataclass(frozen=True)
class MountResult:
    status: int
    body: dict


def prepare_panel(db: sqlite3.Connection, exhibit: Exhibit, panel: str, package: IssuePackage,
                  *, fault_for: Callable[[str, str, int, int], str | None] | None = None) -> MountResult:
    if get_active_show(db, exhibit.exhibit_id) is not None:
        raise ShowConflict('maintenance_while_open')
    require_panel_name(panel)
    require_mount_compatible(exhibit, package)
    ensure_device(db, exhibit)
    device_id = exhibit.device_id
    begin_preparation(db, device_id, panel)

    try:
        for row, column in exhibit.layout.coordinates():
            fault = fault_for(device_id, panel, row, column) if fault_for else None
            write_cell(db, device_id, panel, row, column, package.cells[row - 1][column - 1], fault=fault)
    except DeviceWriteError as exc:
        mark_failed(db, device_id, panel, str(exc))
        return MountResult(503, {'state': 'failed', 'panel': panel, 'error': str(exc),
                                 'row': exc.row, 'column': exc.column})

    if read_panel(db, device_id, panel, exhibit.layout) != package.cells:
        mark_failed(db, device_id, panel, 'readback_mismatch')
        return MountResult(503, {'state': 'failed', 'panel': panel, 'error': 'readback_mismatch'})

    receipt = mark_ready(db, panel, package)
    return MountResult(201, {'state': 'ready', 'receipt': asdict(receipt)})

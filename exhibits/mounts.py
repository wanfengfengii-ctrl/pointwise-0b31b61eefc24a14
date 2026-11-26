from exhibits.catalog import Exhibit
from issues.packages import IssuePackage

PANEL_NAMES = ('P', 'Q')


def require_panel_name(value: str) -> str:
    if value not in PANEL_NAMES:
        raise ValueError('invalid_panel')
    return value


def require_mount_compatible(exhibit: Exhibit, package: IssuePackage) -> None:
    if (package.exhibit_id, package.device_id, package.layout) != (
        exhibit.exhibit_id, exhibit.device_id, exhibit.layout
    ):
        raise ValueError('mount_layout_mismatch')

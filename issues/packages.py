from dataclasses import asdict, dataclass

from exhibits.layout import LayoutSpec, validate_layout


@dataclass(frozen=True)
class IssuePackage:
    issue_id: int
    exhibit_id: str
    device_id: str
    layout: LayoutSpec
    proof_id: int
    draft_revision: int
    cells: tuple[tuple[str, ...], ...]


def encode_package(package: IssuePackage) -> dict:
    encoded = asdict(package)
    encoded['cells'] = [list(line) for line in package.cells]
    return encoded


def decode_package(value: dict) -> IssuePackage:
    layout = LayoutSpec(**value['layout'])
    validate_layout(layout.rows, layout.columns, layout.cell_width)
    cells = value['cells']
    if not isinstance(cells, list) or len(cells) != layout.rows:
        raise ValueError('invalid_package_grid')
    for line in cells:
        if (not isinstance(line, list) or len(line) != layout.columns
                or any(not isinstance(cell, str) for cell in line)):
            raise ValueError('invalid_package_grid')
    return IssuePackage(value['issue_id'], value['exhibit_id'], value['device_id'], layout,
                        value['proof_id'], value['draft_revision'], tuple(tuple(line) for line in cells))

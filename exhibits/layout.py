from dataclasses import dataclass
from typing import Iterator


@dataclass(frozen=True)
class LayoutSpec:
    revision: str
    rows: int
    columns: int
    cell_width: int

    def coordinates(self) -> Iterator[tuple[int, int]]:
        for row in range(1, self.rows + 1):
            for column in range(1, self.columns + 1):
                yield row, column


def validate_layout(rows: int, columns: int, cell_width: int) -> None:
    for name, value in (("rows", rows), ("columns", columns), ("cell_width", cell_width)):
        if type(value) is not int or value < 1:
            raise ValueError(name)

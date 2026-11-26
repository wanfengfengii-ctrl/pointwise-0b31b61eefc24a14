from editorial.http import Endpoint, JsonError, JsonResponse, get_json, require_number, require_text
from exhibits.layout import validate_layout
from exhibits.mounts import require_mount_compatible
from issues.packages import decode_package

from board.cells import DeviceWriteError
from board.live import (
    LiveSwapNotFound,
    begin_swap,
    discard_swap,
    flip_swap,
    swap_view,
    write_cell_action,
)
from floor.sessions import ShowConflict


def _issue_package(editorial_url: str, issue_id: int):
    data = get_json(editorial_url, f'/issues/{issue_id}')
    try:
        package = decode_package(data)
        if package.issue_id != issue_id:
            raise ValueError('issue mismatch')
        validate_layout(package.layout.rows, package.layout.columns, package.layout.cell_width)
        return package
    except (KeyError, TypeError, ValueError) as exc:
        raise JsonError(503, 'invalid_editorial_issue') from exc


def live_swap_endpoints(store, editorial_url: str, known_exhibit) -> list[Endpoint]:
    def begin(params, body):
        exhibit_id = params['exhibit_id']
        swap_id = params['swap_id']
        show_id = require_text(body, 'show_id')
        issue_id = require_number(body.get('issue_id'), 'issue_id')
        exhibit = known_exhibit(exhibit_id)
        package = _issue_package(editorial_url, issue_id)
        try:
            require_mount_compatible(exhibit, package)
            with store.write_transaction() as db:
                result = begin_swap(db, exhibit, swap_id, show_id, package)
        except ShowConflict as exc:
            raise JsonError(409, str(exc)) from exc
        except ValueError as exc:
            raise JsonError(422, str(exc)) from exc
        return JsonResponse(200, result)

    def cell(params, body):
        exhibit_id = params['exhibit_id']
        swap_id = params['swap_id']
        row = require_number(body.get('row'), 'row')
        column = require_number(body.get('column'), 'column')
        exhibit = known_exhibit(exhibit_id)
        try:
            with store.write_transaction() as db:
                result = write_cell_action(
                    db, exhibit, swap_id, row, column, fault_for=store.fault_for
                )
        except LiveSwapNotFound as exc:
            raise JsonError(404, exc.args[0]) from exc
        except ShowConflict as exc:
            raise JsonError(409, str(exc)) from exc
        except DeviceWriteError as exc:
            raise JsonError(503, str(exc), row=exc.row, column=exc.column) from exc
        except ValueError as exc:
            raise JsonError(422, str(exc)) from exc
        return JsonResponse(200, result)

    def flip(params, _body):
        exhibit = known_exhibit(params['exhibit_id'])
        try:
            with store.write_transaction() as db:
                result = flip_swap(db, exhibit, params['swap_id'])
        except LiveSwapNotFound as exc:
            raise JsonError(404, exc.args[0]) from exc
        except ShowConflict as exc:
            raise JsonError(409, str(exc)) from exc
        return JsonResponse(200, result)

    def discard(params, _body):
        exhibit = known_exhibit(params['exhibit_id'])
        try:
            with store.write_transaction() as db:
                result = discard_swap(db, exhibit, params['swap_id'])
        except LiveSwapNotFound as exc:
            raise JsonError(404, exc.args[0]) from exc
        except ShowConflict as exc:
            raise JsonError(409, str(exc)) from exc
        return JsonResponse(200, result)

    def read(params, _body):
        try:
            with store.read_snapshot() as db:
                result = swap_view(db, params['exhibit_id'], params['swap_id'])
        except LiveSwapNotFound as exc:
            raise JsonError(404, exc.args[0]) from exc
        return JsonResponse(200, result)

    base = '/exhibits/{exhibit_id}/live-swaps/{swap_id}'
    return [
        Endpoint('POST', base, begin),
        Endpoint('POST', base + '/cells', cell),
        Endpoint('POST', base + '/flip', flip),
        Endpoint('POST', base + '/discard', discard),
        Endpoint('GET', base, read),
    ]

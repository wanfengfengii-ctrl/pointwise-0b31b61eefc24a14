from urllib.parse import quote

from editorial.http import (
    Endpoint,
    JsonError,
    JsonResponse,
    UpstreamTransportError,
    request_json,
    require_number,
    require_text,
)
from editorial.live import (
    LiveSwapParameterConflict,
    apply_board_view,
    create_order,
    get_order,
    get_stored_action,
    local_view,
    save_board_result,
)
from editorial.storage import EditorialStore
from exhibits.catalog import get_exhibit
from issues.signatures import get_issue_package


_PENDING = object()
_TRANSPORT_ERRORS = {'relay_target_unavailable', 'relay_gate_expired', 'board_unavailable'}


def live_swap_endpoints(store: EditorialStore, board_url: str | None) -> list[Endpoint]:
    def board_path(params: dict, suffix: str = '') -> str:
        exhibit = quote(params['exhibit_id'], safe='')
        swap = quote(params['swap_id'], safe='')
        path = f'/exhibits/{exhibit}/live-swaps/{swap}'
        return path + (f'/{suffix}' if suffix else '')

    def call_board(method: str, path: str, payload: dict | None = None):
        if board_url is None:
            raise JsonError(503, 'board_url_not_configured')
        try:
            return request_json(method, board_url, path, payload if payload is not None else {})
        except UpstreamTransportError:
            return _PENDING
        except JsonError as exc:
            if exc.status in (502, 504) or (
                exc.status == 503 and exc.body.get('error') in _TRANSPORT_ERRORS
            ):
                return _PENDING
            raise

    def pending(swap_id: str) -> JsonResponse:
        return JsonResponse(202, {'swap_id': swap_id, 'state': 'pending'})

    def prepare(params: dict, body: dict | None = None, *, begin: bool = False):
        exhibit_id = params['exhibit_id']
        swap_id = params['swap_id']
        with store.transaction() as db:
            try:
                exhibit = get_exhibit(db, exhibit_id)
                if begin:
                    issue_id = require_number(body.get('issue_id'), 'issue_id')
                    package = get_issue_package(db, issue_id)
                    if package.exhibit_id != exhibit_id:
                        raise JsonError(422, 'issue_exhibit_mismatch')
                    show_id = require_text(body, 'show_id')
                    try:
                        order = create_order(db, exhibit_id, swap_id, show_id, issue_id)
                    except LiveSwapParameterConflict as exc:
                        raise JsonError(409, str(exc)) from exc
                else:
                    order = get_order(db, exhibit_id, swap_id)
                    if order is None:
                        raise LookupError('unknown_live_swap')
                    package = get_issue_package(db, order['issue_id'])
                return exhibit, package, dict(order)
            except LookupError as exc:
                raise JsonError(404, exc.args[0] if exc.args else 'unknown_resource') from exc

    def begin(params, body):
        exhibit, package, order = prepare(params, body, begin=True)
        swap_id = params['swap_id']
        with store.transaction() as db:
            stored = get_stored_action(db, exhibit.exhibit_id, swap_id, 'begin')
        if stored is not None:
            return JsonResponse(200, stored)

        result = call_board('POST', board_path(params), {
            'show_id': order['show_id'],
            'issue_id': order['issue_id'],
        })
        if result is _PENDING:
            return pending(swap_id)
        with store.transaction() as db:
            envelope = save_board_result(db, exhibit.exhibit_id, swap_id, result)
        return JsonResponse(200, envelope)

    def write_cell(params, body):
        row_number = require_number(body.get('row'), 'row')
        column_number = require_number(body.get('column'), 'column')
        exhibit, _package, order = prepare(params)
        swap_id = params['swap_id']
        key = f'write:{row_number}:{column_number}'

        with store.transaction() as db:
            stored = get_stored_action(db, exhibit.exhibit_id, swap_id, key)
        if stored is not None:
            return JsonResponse(200, stored)
        if order['status'] in ('visible', 'discarded'):
            raise JsonError(409, f"live_swap_{order['status']}")
        if not (1 <= row_number <= exhibit.layout.rows and
                1 <= column_number <= exhibit.layout.columns):
            raise JsonError(422, 'invalid_coordinate')

        result = call_board('POST', board_path(params, 'cells'),
                            {'row': row_number, 'column': column_number})
        if result is _PENDING:
            return pending(swap_id)
        with store.transaction() as db:
            envelope = save_board_result(db, exhibit.exhibit_id, swap_id, result)
        return JsonResponse(200, envelope)

    def terminal(action: str, params, body):
        exhibit, _package, order = prepare(params, body)
        swap_id = params['swap_id']
        with store.transaction() as db:
            stored = get_stored_action(db, exhibit.exhibit_id, swap_id, action)
        if stored is not None:
            return JsonResponse(200, stored)
        opposite = 'discard' if action == 'flip' else 'flip'
        with store.transaction() as db:
            opposite_stored = get_stored_action(db, exhibit.exhibit_id, swap_id, opposite)
        if opposite_stored is not None:
            raise JsonError(409, 'live_swap_discarded' if action == 'flip' else 'live_swap_visible')
        if order['status'] in ('visible', 'discarded'):
            raise JsonError(409, f"live_swap_{order['status']}")

        result = call_board('POST', board_path(params, action), {})
        if result is _PENDING:
            return pending(swap_id)
        with store.transaction() as db:
            envelope = save_board_result(db, exhibit.exhibit_id, swap_id, result)
        return JsonResponse(200, envelope)

    def flip(params, body):
        return terminal('flip', params, body)

    def discard(params, body):
        return terminal('discard', params, body)

    def read(params, _body):
        exhibit_id = params['exhibit_id']
        swap_id = params['swap_id']
        with store.transaction(write=False) as db:
            try:
                view = local_view(db, exhibit_id, swap_id)
            except LookupError as exc:
                raise JsonError(404, exc.args[0] if exc.args else 'unknown_resource') from exc

        if board_url is not None:
            try:
                board_view = request_json('GET', board_url, board_path(params))
            except JsonError as exc:
                if exc.status != 404:
                    board_view = None
                else:
                    board_view = None
            except UpstreamTransportError:
                board_view = None
            if board_view is not None:
                with store.transaction() as db:
                    view = apply_board_view(db, exhibit_id, swap_id, board_view)
        return JsonResponse(200, view)

    base = '/exhibits/{exhibit_id}/live-swaps/{swap_id}'
    return [
        Endpoint('POST', base, begin),
        Endpoint('POST', base + '/cells', write_cell),
        Endpoint('POST', base + '/flip', flip),
        Endpoint('POST', base + '/discard', discard),
        Endpoint('GET', base, read),
    ]

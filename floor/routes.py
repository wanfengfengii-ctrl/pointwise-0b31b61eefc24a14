from dataclasses import asdict

from board.storage import BoardStore
from editorial.http import Endpoint, JsonError, JsonResponse, require_text
from floor.closeout import close_show, read_record
from floor.display import read_visible
from floor.opening import OpenReceipt, open_show
from floor.sessions import ShowConflict, get_show


def floor_endpoints(store: BoardStore, known_exhibit) -> list[Endpoint]:
    def opening(params, body):
        show_id = require_text(body, 'show_id')
        panel = require_text(body, 'panel')
        exhibit = known_exhibit(params['exhibit_id'])
        try:
            with store.write_transaction() as db:
                receipt = open_show(db, exhibit, show_id, panel)
        except ShowConflict as exc:
            raise JsonError(409, str(exc)) from exc
        except ValueError as exc:
            raise JsonError(422, str(exc)) from exc
        return JsonResponse(201, asdict(receipt))

    def opening_read(params, _body):
        with store.read_snapshot() as db:
            session = get_show(db, params['show_id'])
        if session is None:
            raise JsonError(404, 'unknown_opening_receipt')
        return JsonResponse(200, asdict(OpenReceipt.from_session(session)))

    def visible(params, _body):
        exhibit = known_exhibit(params['exhibit_id'])
        try:
            with store.read_snapshot() as db:
                result = read_visible(db, exhibit)
        except ShowConflict as exc:
            raise JsonError(409, str(exc)) from exc
        return JsonResponse(200, asdict(result))

    def closing(params, body):
        show_id = require_text(body, 'show_id')
        exhibit = known_exhibit(params['exhibit_id'])
        try:
            with store.write_transaction() as db:
                record = close_show(db, exhibit, show_id)
        except ShowConflict as exc:
            raise JsonError(409, str(exc)) from exc
        return JsonResponse(200, record)

    def record(params, _body):
        try:
            with store.read_snapshot() as db:
                result = read_record(db, params['show_id'])
        except LookupError as exc:
            raise JsonError(404, exc.args[0]) from exc
        return JsonResponse(200, result)

    return [Endpoint('POST', '/exhibits/{exhibit_id}/open', opening),
            Endpoint('GET', '/openings/{show_id}', opening_read),
            Endpoint('GET', '/exhibits/{exhibit_id}/visible', visible),
            Endpoint('POST', '/exhibits/{exhibit_id}/close', closing),
            Endpoint('GET', '/records/{show_id}', record)]

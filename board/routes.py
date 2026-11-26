import argparse
from dataclasses import asdict
from urllib.parse import quote

from board.device import get_device_exhibit
from board.live_routes import live_swap_endpoints
from board.mounting import prepare_panel
from board.readback import get_mount_receipt
from board.storage import BoardStore
from editorial.http import (Endpoint, JsonError, JsonResponse, get_json, require_number,
                            require_text, serve_loopback, validate_loopback_url)
from exhibits.catalog import Exhibit
from exhibits.layout import LayoutSpec, validate_layout
from floor.routes import floor_endpoints
from floor.sessions import ShowConflict, get_active_show
from issues.packages import decode_package


def board_endpoints(store: BoardStore, editorial_url: str) -> list[Endpoint]:
    def catalog_exhibit(exhibit_id):
        data = get_json(editorial_url, '/exhibits/' + quote(exhibit_id, safe=''))
        try:
            layout = LayoutSpec(**data['layout'])
            validate_layout(layout.rows, layout.columns, layout.cell_width)
            if data['exhibit_id'] != exhibit_id:
                raise ValueError('exhibit mismatch')
            return Exhibit(exhibit_id, data['device_id'], layout)
        except (KeyError, TypeError, ValueError) as exc:
            raise JsonError(503, 'invalid_editorial_exhibit') from exc

    def known_exhibit(exhibit_id):
        with store.read_snapshot() as db:
            local = get_device_exhibit(db, exhibit_id)
        return local if local is not None else catalog_exhibit(exhibit_id)

    def mount(params, body):
        exhibit_id = params['exhibit_id']
        panel = require_text(body, 'panel')
        issue_id = require_number(body.get('issue_id'), 'issue_id')
        with store.read_snapshot() as db:
            if get_active_show(db, exhibit_id) is not None:
                raise JsonError(409, 'maintenance_while_open')
        exhibit = catalog_exhibit(exhibit_id)
        data = get_json(editorial_url, f'/issues/{issue_id}')
        try:
            package = decode_package(data)
            if package.issue_id != issue_id:
                raise ValueError('issue mismatch')
        except (KeyError, TypeError, ValueError) as exc:
            raise JsonError(503, 'invalid_editorial_issue') from exc
        try:
            with store.write_transaction() as db:
                result = prepare_panel(db, exhibit, panel, package, fault_for=store.fault_for)
        except ShowConflict as exc:
            raise JsonError(409, str(exc)) from exc
        except ValueError as exc:
            raise JsonError(422, str(exc)) from exc
        return JsonResponse(result.status, result.body)

    def receipt(params, _body):
        mount_id = require_number(params['mount_id'], 'mount_id', path=True)
        try:
            with store.read_snapshot() as db:
                original = get_mount_receipt(db, mount_id)
        except LookupError as exc:
            raise JsonError(404, exc.args[0]) from exc
        return JsonResponse(200, {'state': 'ready', 'receipt': asdict(original)})

    return [Endpoint('POST', '/exhibits/{exhibit_id}/mount', mount),
            Endpoint('GET', '/mounts/{mount_id}', receipt)] + floor_endpoints(store, known_exhibit) + live_swap_endpoints(
        store, editorial_url, known_exhibit
    )


def serve_board(path, editorial_url: str, port: int = 8102, *, fault_for=None):
    validate_loopback_url(editorial_url)
    store = BoardStore(path, fault_for=fault_for)
    store.initialize()
    return serve_loopback(board_endpoints(store, editorial_url), port)


def main() -> None:
    parser = argparse.ArgumentParser(description='Run the workshop signboard service')
    parser.add_argument('--db', required=True)
    parser.add_argument('--editorial', required=True)
    parser.add_argument('--port', type=int, default=8102)
    args = parser.parse_args()
    with serve_board(args.db, args.editorial, args.port) as server:
        print(f'Signboard http://127.0.0.1:{server.server_port}', flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == '__main__':
    main()

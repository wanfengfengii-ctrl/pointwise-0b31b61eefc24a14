import argparse
from dataclasses import asdict

from editorial.drafts import DraftConflict, save_draft
from editorial.http import Endpoint, JsonError, JsonResponse, require_number, serve_loopback, validate_loopback_url
from editorial.live_routes import live_swap_endpoints
from editorial.proofs import ProofError, create_proof
from editorial.revisions import get_draft_revision
from editorial.storage import EditorialStore
from exhibits.catalog import get_exhibit
from exhibits.routes import exhibit_endpoints
from issues.routes import issue_endpoints


def editorial_endpoints(store: EditorialStore, board_url: str | None = None) -> list[Endpoint]:
    def draft(params, body):
        if 'expected_revision' not in body:
            raise JsonError(422, 'invalid_field', field='expected_revision')
        expected = body['expected_revision']
        if expected is not None:
            expected = require_number(expected, 'expected_revision')
        try:
            with store.transaction() as db:
                revision = save_draft(db, params['exhibit_id'], expected, body.get('cells'))
        except LookupError as exc:
            raise JsonError(404, exc.args[0]) from exc
        except DraftConflict as exc:
            raise JsonError(409, str(exc), current_revision=exc.current_revision) from exc
        except ValueError as exc:
            raise JsonError(422, str(exc)) from exc
        return JsonResponse(201, asdict(revision))

    def draft_read(params, _body):
        revision_id = require_number(params['revision'], 'revision', path=True)
        exhibit_id = params['exhibit_id']
        try:
            with store.transaction(write=False) as db:
                get_exhibit(db, exhibit_id)
                revision = get_draft_revision(db, exhibit_id, revision_id)
        except LookupError as exc:
            raise JsonError(404, exc.args[0]) from exc
        return JsonResponse(200, asdict(revision))

    def proof(params, body):
        revision_id = require_number(body.get('draft_revision'), 'draft_revision')
        try:
            with store.transaction() as db:
                result = create_proof(db, params['exhibit_id'], revision_id)
        except LookupError as exc:
            raise JsonError(404, exc.args[0]) from exc
        except ProofError as exc:
            raise JsonError(422, str(exc), **exc.details) from exc
        return JsonResponse(201, asdict(result))

    return exhibit_endpoints(store) + issue_endpoints(store) + [
        Endpoint('POST', '/exhibits/{exhibit_id}/drafts', draft),
        Endpoint('GET', '/exhibits/{exhibit_id}/drafts/{revision}', draft_read),
        Endpoint('POST', '/exhibits/{exhibit_id}/proofs', proof),
    ] + live_swap_endpoints(store, board_url)


def serve_editorial(path, port: int = 8101, board_url: str | None = None):
    if board_url is not None:
        validate_loopback_url(board_url)
    store = EditorialStore(path)
    store.initialize()
    return serve_loopback(editorial_endpoints(store, board_url), port)


def main() -> None:
    parser = argparse.ArgumentParser(description='Run the workshop editorial service')
    parser.add_argument('--db', required=True)
    parser.add_argument('--port', type=int, default=8101)
    parser.add_argument('--board', default=None, help='loopback base URL of the board service')
    args = parser.parse_args()
    with serve_editorial(args.db, args.port, args.board) as server:
        print(f'Editorial http://127.0.0.1:{server.server_port}', flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == '__main__':
    main()

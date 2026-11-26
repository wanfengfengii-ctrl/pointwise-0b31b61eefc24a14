from dataclasses import asdict

from editorial.http import Endpoint, JsonError, JsonResponse, require_text
from editorial.storage import EditorialStore
from exhibits.catalog import ExhibitConflict, get_exhibit, register_exhibit


def exhibit_endpoints(store: EditorialStore) -> list[Endpoint]:
    def register(_params, body):
        exhibit_id = require_text(body, 'exhibit_id')
        device_id = require_text(body, 'device_id')
        try:
            with store.transaction() as db:
                exhibit, created = register_exhibit(
                    db, exhibit_id, device_id, body.get('rows'), body.get('columns'), body.get('cell_width')
                )
        except ValueError as exc:
            raise JsonError(422, 'invalid_layout', field=exc.args[0]) from exc
        except ExhibitConflict as exc:
            raise JsonError(409, str(exc)) from exc
        return JsonResponse(201 if created else 200, asdict(exhibit))

    def read(params, _body):
        try:
            with store.transaction(write=False) as db:
                exhibit = get_exhibit(db, params['exhibit_id'])
        except LookupError as exc:
            raise JsonError(404, exc.args[0]) from exc
        return JsonResponse(200, asdict(exhibit))

    return [Endpoint('POST', '/exhibits', register), Endpoint('GET', '/exhibits/{exhibit_id}', read)]

from editorial.http import Endpoint, JsonError, JsonResponse, require_number
from editorial.storage import EditorialStore
from issues.eligibility import StaleProof
from issues.packages import encode_package
from issues.signatures import get_issue_package, issue_proof


def issue_endpoints(store: EditorialStore) -> list[Endpoint]:
    def issue(params, body):
        proof_id = require_number(body.get('proof_id'), 'proof_id')
        try:
            with store.transaction() as db:
                package = issue_proof(db, params['exhibit_id'], proof_id)
        except LookupError as exc:
            raise JsonError(404, exc.args[0]) from exc
        except StaleProof as exc:
            raise JsonError(409, str(exc)) from exc
        return JsonResponse(201, encode_package(package))

    def issue_read(params, _body):
        issue_id = require_number(params['issue_id'], 'issue_id', path=True)
        try:
            with store.transaction(write=False) as db:
                package = get_issue_package(db, issue_id)
        except LookupError as exc:
            raise JsonError(404, exc.args[0]) from exc
        return JsonResponse(200, encode_package(package))

    return [Endpoint('POST', '/exhibits/{exhibit_id}/issues', issue),
            Endpoint('GET', '/issues/{issue_id}', issue_read)]

"""The API's calls of signing in through providers (docs/api.md, "The admin's sign-in" and the identities' calls): the
Sign-in tab's twins under /api/v1/server/sign_in and /api/v1/server/invitations (signin_tab.py), each an admin's.

routes(site, caller) gives api.routes its routes; `caller` is api.py's token check (_caller), so these calls take
the same tokens, scopes and admin rights as every other.
"""

from starlette.responses import JSONResponse
from starlette.routing import Route

from opendmt3.server.services import invitations as inv
from opendmt3.server.web import signin_tab
from opendmt3.server.web.api import BadField, _error, _json_object, _optional_text, _text
from opendmt3.server.web.common import _log_change
from opendmt3.server.web.work import long, threaded


def _fields(body):
    """A call's "fields": {field: value or null}, or a BadField."""
    fields = body.get("fields", {})
    if not isinstance(fields, dict):
        raise BadField("fields is an object of the provider's fields")
    return fields


def routes(site, caller):

    def admin(request):
        """(the admin's row, None), or (None, the error to answer)."""
        return caller(request, admin=True)

    def settings_refused(e):
        return _error(409, "fixed", str(e)) if e.fixed else _error(400, "refused", str(e))

    def unknown(e):
        return _error(404, "unknown_provider", str(e))

    # ------------------------------------------------------------------------------------ the tab and its order

    async def sign_in(request):
        """GET: the Sign-in tab. PATCH {"order": [keys]}: the providers in that order."""
        body = await _json_object(request) if request.method == "PATCH" else None
        return await threaded(_sign_in, request, body)

    def _sign_in(request, body):
        row, refused = admin(request)
        if refused:
            return refused
        if request.method == "PATCH":
            keys = body.get("order") if isinstance(body, dict) else None
            if not isinstance(keys, list) or not all(isinstance(k, str) for k in keys):
                return _error(400, "bad_request", "send JSON: {\"order\": [\"key\", ...]}")
            try:
                signin_tab.order(site, keys)
            except signin_tab.SettingsError as e:
                return settings_refused(e)
            _log_change(site, row["who"], "changed the settings signin.providers")
        return JSONResponse(signin_tab.model(site, request))

    # ------------------------------------------------------------------------------------------- providers

    async def providers(request):
        """POST {"key", "kind", "fields"}: a new provider at the end of the list."""
        body = await _json_object(request)
        return await threaded(_add, request, body)

    def _add(request, body):
        row, refused = admin(request)
        if refused:
            return refused
        if not isinstance(body, dict):
            return _error(400, "bad_request", "send JSON: {\"key\", \"kind\", \"fields\": {...}}")
        key, kind, fields = _text(body, "key").strip(), _text(body, "kind").strip(), _fields(body)
        try:
            signin_tab.add(site, key, kind, fields)
        except signin_tab.SettingsError as e:
            return settings_refused(e)
        _log_change(site, row["who"], "added the sign-in provider %s" % key)
        return JSONResponse(signin_tab.one(site, request, key), status_code=201)

    async def provider(request):
        """GET: one provider. PATCH {"fields"}: its fields kept (null: the default again). DELETE: taken out."""
        body = await _json_object(request) if request.method == "PATCH" else None
        return await threaded(_provider, request, body)

    def _provider(request, body):
        row, refused = admin(request)
        if refused:
            return refused
        key = request.path_params["key"]
        try:
            if request.method == "PATCH":
                if not isinstance(body, dict):
                    return _error(400, "bad_request", "send JSON: {\"fields\": {...}}")
                fields = _fields(body)
                signin_tab.change(site, key, fields)
                # The keys alone, never a value (a secret's included), as the settings' changes are logged.
                _log_change(site, row["who"], "changed the settings %s" % ", ".join(
                    "signin.%s.%s" % (key, name) for name in sorted(fields)))
            elif request.method == "DELETE":
                signin_tab.remove(site, key)
                _log_change(site, row["who"], "removed the sign-in provider %s" % key)
                return JSONResponse({"removed": key})
            return JSONResponse(signin_tab.one(site, request, key))
        except signin_tab.NotFound as e:
            return unknown(e)
        except signin_tab.SettingsError as e:
            return settings_refused(e)

    async def provider_test(request):
        """POST: what the provider says of itself now (its discovery and keys, or the directory's sign-in)."""
        return await long(_provider_test, request)

    def _provider_test(request):
        _, refused = admin(request)
        if refused:
            return refused
        try:
            return JSONResponse(signin_tab.test(site, request.path_params["key"]))
        except signin_tab.NotFound as e:
            return unknown(e)

    async def provider_person(request):
        """POST {"name", "password"}: a directory person tried, nothing made."""
        body = await _json_object(request)
        return await long(_provider_person, request, body)

    def _provider_person(request, body):
        _, refused = admin(request)
        if refused:
            return refused
        if not isinstance(body, dict):
            return _error(400, "bad_request", "send JSON: {\"name\", \"password\"}")
        try:
            return JSONResponse(signin_tab.test_person(site, request.path_params["key"], _text(body, "name"),
                                                       _text(body, "password")))
        except signin_tab.NotFound as e:
            return unknown(e)
        except signin_tab.Refused as e:
            return _error(400, "refused", str(e))

    async def provider_find(request):
        """POST {"name"}: the directory's people the name finds."""
        body = await _json_object(request)
        return await long(_provider_find, request, body)

    def _provider_find(request, body):
        from opendmt3.server.services.reach import Unreachable
        _, refused = admin(request)
        if refused:
            return refused
        if not isinstance(body, dict):
            return _error(400, "bad_request", "send JSON: {\"name\"}")
        try:
            return JSONResponse({"people": signin_tab.find(site, request.path_params["key"], _text(body, "name"))})
        except signin_tab.NotFound as e:
            return unknown(e)
        except signin_tab.Refused as e:
            return _error(400, "refused", str(e))
        except Unreachable as e:
            return _error(503, "provider_unreachable", str(e))

    async def provider_check(request):
        """POST: the provider's standing check, now."""
        return await long(_provider_check, request)

    def _provider_check(request):
        _, refused = admin(request)
        if refused:
            return refused
        try:
            return JSONResponse(signin_tab.check(site, request.path_params["key"]))
        except signin_tab.NotFound as e:
            return unknown(e)

    # ----------------------------------------------------------------------------------------- invitations

    async def invitations(request):
        """GET: every invitation. POST {"provider", "login_id", "note"}: a new one, with its link and QR code."""
        body = await _json_object(request) if request.method == "POST" else None
        return await threaded(_invitations, request, body)

    def _invitations(request, body):
        row, refused = admin(request)
        if refused:
            return refused
        if request.method == "POST":
            body = body if isinstance(body, dict) else {}
            try:
                made = signin_tab.invite(site, request, row["who"], provider=_optional_text(body, "provider"),
                                         login_id=_optional_text(body, "login_id"),
                                         note=_optional_text(body, "note"))
            except signin_tab.NotFound as e:
                return _error(404, "unknown_provider" if "provider" in str(e) else "unknown_player", str(e))
            except inv.InvitationError as e:
                return _error(400, "refused", str(e))
            _log_change(site, row["who"], "made the invitation %s" % made["id"])
            return JSONResponse(made, status_code=201)
        return JSONResponse({"invitations": signin_tab.invitations(site)})

    def invitation(request):
        """DELETE: an open invitation taken back."""
        row, refused = admin(request)
        if refused:
            return refused
        invitation_id = request.path_params["id"]
        try:
            signin_tab.revoke(site, invitation_id)
        except inv.InvitationError as e:
            return _error(404, "unknown_invitation", str(e))
        _log_change(site, row["who"], "revoked the invitation %s" % invitation_id)
        return JSONResponse({"revoked": invitation_id})

    return [
        Route("/api/v1/server/sign_in", sign_in, methods=["GET", "PATCH"]),
        Route("/api/v1/server/sign_in/providers", providers, methods=["POST"]),
        Route("/api/v1/server/sign_in/providers/{key}", provider, methods=["GET", "PATCH", "DELETE"]),
        Route("/api/v1/server/sign_in/providers/{key}/test", provider_test, methods=["POST"]),
        Route("/api/v1/server/sign_in/providers/{key}/test_person", provider_person, methods=["POST"]),
        Route("/api/v1/server/sign_in/providers/{key}/find", provider_find, methods=["POST"]),
        Route("/api/v1/server/sign_in/providers/{key}/check", provider_check, methods=["POST"]),
        Route("/api/v1/server/invitations", invitations, methods=["GET", "POST"]),
        Route("/api/v1/server/invitations/{id}", invitation, methods=["DELETE"]),
    ]

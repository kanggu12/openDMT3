"""The API's calls of signing in through providers (docs/api.md, "The admin's sign-in" and the identities' calls): the
Sign-in tab's twins under /api/v1/server/sign_in and /api/v1/server/invitations (signin_tab.py), each an admin's.

routes(site, caller) gives api.routes its routes; `caller` is api.py's token check (_caller), so these calls take
the same tokens, scopes and admin rights as every other.
"""

from starlette.responses import JSONResponse
from starlette.routing import Route

from opendmt3.server.services import invitations as inv
from opendmt3.server.web import control, oidc_pages, outside, signin_tab
from opendmt3.server.web.api import BadField, _error, _json_object, _optional_text, _text
from opendmt3.server.web.common import _log_change
from opendmt3.server.web.work import long, threaded


def _fields(body):
    """A call's "fields": {field: value or null}, or a BadField."""
    fields = body.get("fields", {})
    if not isinstance(fields, dict):
        raise BadField("fields is an object of the provider's fields")
    return fields


def routes(site, caller, player_named):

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

    async def provider_groups(request):
        """POST {"name"}: a directory's groups the name finds (to pick the groups that may sign in)."""
        body = await _json_object(request)
        return await long(_provider_groups, request, body)

    def _provider_groups(request, body):
        from opendmt3.server.services.reach import Unreachable
        _, refused = admin(request)
        if refused:
            return refused
        if not isinstance(body, dict):
            return _error(400, "bad_request", "send JSON: {\"name\"}")
        try:
            return JSONResponse({"groups": signin_tab.find_groups(site, request.path_params["key"],
                                                                  _text(body, "name"))})
        except signin_tab.NotFound as e:
            return unknown(e)
        except signin_tab.Refused as e:
            return _error(400, "refused", str(e))
        except Unreachable as e:
            return _error(503, "provider_unreachable", str(e))

    async def draft_test(request):
        """POST {"kind", "fields"}: a provider not kept yet, tried with these fields (the new provider's steps)."""
        body = await _json_object(request)
        return await long(_draft_test, request, body)

    def _draft_test(request, body):
        _, refused = admin(request)
        if refused:
            return refused
        if not isinstance(body, dict):
            return _error(400, "bad_request", "send JSON: {\"kind\", \"fields\": {...}}")
        try:
            return JSONResponse(signin_tab.test_draft(site, _text(body, "kind"), _fields(body)))
        except signin_tab.Refused as e:
            return _error(400, "refused", str(e))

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

    def invitation_link(request):
        """POST: a new link for an open invitation (the old one stops working), with its QR code."""
        row, refused = admin(request)
        if refused:
            return refused
        invitation_id = request.path_params["id"]
        try:
            made = signin_tab.renew(site, request, invitation_id)
        except inv.InvitationError as e:
            return _error(404, "unknown_invitation", str(e))
        _log_change(site, row["who"], "made a new link for the invitation %s" % invitation_id)
        return JSONResponse(made)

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

    # ------------------------------------------------------------------------------ an account's ways in

    def linked_refused(e):
        status = {"wrong_sign_in": 401, "linked": 409, "last_way_in": 409, "unknown_identity": 404}[e.code]
        return _error(status, e.code, str(e))

    async def my_identities(request):
        """GET: the caller's ways in. POST {"provider", "name", "password"}: a directory person linked, by signing in
        as them there; an OpenID Connect provider's link starts on the Account page (its address answered)."""
        body = await _json_object(request) if request.method == "POST" else None
        return await long(_my_identities, request, body)

    def _my_identities(request, body):
        row, refused = caller(request)
        if refused:
            return refused
        if request.method == "POST":
            if not isinstance(body, dict):
                return _error(400, "bad_request", "send JSON: {\"provider\", \"name\", \"password\"}")
            key = _text(body, "provider").strip()
            try:
                found = next((p for p in outside.configured(site) if p.key == key), None)
                if found is None:
                    return _error(404, "unknown_provider", "there is no provider %s" % key)
                if found.kind == "oidc":
                    # Linked in the browser, signed in to the site (the link ties the provider's person to the
                    # account that started it): the Account page's Link.
                    return JSONResponse(dict(signin_tab.ways_in(site, row), address=oidc_pages.base(site, request)
                                             + "/account"))
                signin_tab.link_directory(site, row, key, _text(body, "name"), _text(body, "password"))
            except signin_tab.Refused as e:
                return _error(400, "refused", str(e))
            except signin_tab.Linked as e:
                return linked_refused(e)
        return JSONResponse(signin_tab.ways_in(site, row))

    def my_identity(request):
        """DELETE: one way in taken off the caller's account (never its last)."""
        row, refused = caller(request)
        if refused:
            return refused
        try:
            signin_tab.unlink(site, row["id"], request.path_params["id"], row["who"])
        except signin_tab.Linked as e:
            return linked_refused(e)
        return JSONResponse(signin_tab.ways_in(site, row))

    def _account(login_id):
        return site.accounts().by_login(login_id)

    async def player_identities(request):
        """GET: a player's ways in. POST {"provider", "subject"}: a directory person linked to them (find's subject)."""
        body = await _json_object(request) if request.method == "POST" else None
        return await long(_player_identities, request, body)

    def _player_identities(request, body):
        row, login_id, refused = player_named(request)
        if refused:
            return refused
        if request.method == "POST":
            from opendmt3.server.services.reach import Unreachable
            if not isinstance(body, dict):
                return _error(400, "bad_request", "send JSON: {\"provider\", \"subject\"}")
            try:
                signin_tab.link_subject(site, login_id, _text(body, "provider").strip(), _text(body, "subject"),
                                        row["who"])
            except signin_tab.NotFound as e:
                return _error(404, "unknown_provider", str(e))
            except signin_tab.Refused as e:
                return _error(400, "refused", str(e))
            except signin_tab.Linked as e:
                return linked_refused(e)
            except Unreachable as e:
                return _error(503, "provider_unreachable", str(e))
        return JSONResponse(signin_tab.ways_in(site, _account(login_id), admin=True))

    def player_identity(request):
        """DELETE: one way in taken off a player's account (never its last)."""
        row, login_id, refused = player_named(request)
        if refused:
            return refused
        account = _account(login_id)
        try:
            signin_tab.unlink(site, account["id"], request.path_params["id"], row["who"])
        except signin_tab.Linked as e:
            return linked_refused(e)
        return JSONResponse(signin_tab.ways_in(site, _account(login_id), admin=True))

    def let_in(request):
        """POST: a held account let in."""
        row, login_id, refused = player_named(request)
        if refused:
            return refused
        store = site.accounts()
        try:
            done = store.let_in(login_id, who=row["who"])
        finally:
            store.db.close()
        if not done:
            return _error(409, "not_held", "%s is not waiting to be let in" % login_id)
        return JSONResponse(control.state(site, login_id))

    async def player_provider(request):
        """POST {"provider": key or null}: the player's home provider, or where their admin right comes from."""
        body = await _json_object(request)
        return await threaded(_player_provider, request, body)

    def _player_provider(request, body):
        row, login_id, refused = player_named(request)
        if refused:
            return refused
        if not isinstance(body, dict) or "provider" not in body:
            return _error(400, "bad_request", "send JSON: {\"provider\": key or null}")
        key = _optional_text(body, "provider")
        if key is not None and key not in signin_tab.provider_keys(site):
            return _error(404, "unknown_provider", "there is no provider %s" % key)
        store = site.accounts()
        try:
            if request.url.path.endswith("/home_provider"):
                store.set_home_provider(login_id, key, who=row["who"])
            else:
                store.set_admin_from(login_id, key, who=row["who"])
        finally:
            store.db.close()
        return JSONResponse(control.state(site, login_id))

    return [
        Route("/api/v1/me/identities", my_identities, methods=["GET", "POST"]),
        Route("/api/v1/me/identities/{id:int}", my_identity, methods=["DELETE"]),
        Route("/api/v1/players/{login_id}/identities", player_identities, methods=["GET", "POST"]),
        Route("/api/v1/players/{login_id}/identities/{id:int}", player_identity, methods=["DELETE"]),
        Route("/api/v1/players/{login_id}/let_in", let_in, methods=["POST"]),
        Route("/api/v1/players/{login_id}/home_provider", player_provider, methods=["POST"]),
        Route("/api/v1/players/{login_id}/admin_from", player_provider, methods=["POST"]),
        Route("/api/v1/server/sign_in", sign_in, methods=["GET", "PATCH"]),
        Route("/api/v1/server/sign_in/providers", providers, methods=["POST"]),
        Route("/api/v1/server/sign_in/providers/{key}", provider, methods=["GET", "PATCH", "DELETE"]),
        Route("/api/v1/server/sign_in/providers/{key}/test", provider_test, methods=["POST"]),
        Route("/api/v1/server/sign_in/providers/{key}/test_person", provider_person, methods=["POST"]),
        Route("/api/v1/server/sign_in/providers/{key}/find", provider_find, methods=["POST"]),
        Route("/api/v1/server/sign_in/providers/{key}/check", provider_check, methods=["POST"]),
        Route("/api/v1/server/sign_in/providers/{key}/find_groups", provider_groups, methods=["POST"]),
        Route("/api/v1/server/sign_in/test", draft_test, methods=["POST"]),
        Route("/api/v1/server/invitations", invitations, methods=["GET", "POST"]),
        Route("/api/v1/server/invitations/{id}", invitation, methods=["DELETE"]),
        Route("/api/v1/server/invitations/{id}/link", invitation_link, methods=["POST"]),
    ]

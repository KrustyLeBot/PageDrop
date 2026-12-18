"""Routes.

    /                       admin page (login form when not logged in)
    /login, /logout         the app's own login (Cloudflare Access adds its 2FA in front)
    /api/sites...           JSON API used by the admin page
    /public/<name>/...      public pages, for anyone
    /private/<name>/...     private pages, for a logged-in user
                            (a page with a password asks for it first, unless the admin is logged in)
    /healthz                for the Docker healthcheck
"""
from __future__ import annotations

import ipaddress
import os
import shutil
import uuid
from pathlib import Path
from urllib.parse import quote, urlsplit

from starlette.applications import Starlette
from starlette.datastructures import UploadFile
from starlette.requests import Request
from starlette.responses import (FileResponse, HTMLResponse, JSONResponse, PlainTextResponse, RedirectResponse,
                                 Response)
from starlette.routing import Route

from . import pages
from .auth import COOKIE, SECURE_COOKIE, Sessions, Throttle, Users, check_csrf, csrf_token
from .config import Config
from .passwords import PasswordError, Passwords, check_password
from .passwords import cookie_name as page_cookie
from .sites import SiteError, Sites, check_name

SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "same-origin",
}
PUBLIC_SANDBOX = ("sandbox allow-scripts allow-forms allow-popups allow-popups-to-escape-sandbox allow-modals "
                  "allow-downloads")
ADMIN_HEADERS = {
    **SECURITY_HEADERS,
    "Cache-Control": "no-store",
    "X-Frame-Options": "DENY",
    "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; "
                               "connect-src 'self'; img-src data:; form-action 'self'; frame-ancestors 'none'; "
                               "base-uri 'none'",
}


def create_app(config: Config) -> Starlette:
    users = Users(config)
    sessions = Sessions(config, users)
    throttle = Throttle()
    sites = Sites(config)
    passwords = Passwords(config)
    unlock_throttle = Throttle()
    sites.cleanup_tmp(older_than=0)

    # ---- helpers ----
    def client_ip(request: Request) -> str:
        peer = request.client.host if request.client else ""
        if config.trust_proxy and _trusted(peer):
            forwarded = request.headers.get("cf-connecting-ip") or \
                request.headers.get("x-forwarded-for", "").split(",")[0].strip()
            if forwarded:
                return forwarded
        return peer

    def _trusted(peer: str) -> bool:
        if not config.trusted_proxies:
            return True
        try:
            address = ipaddress.ip_address(peer)
        except ValueError:
            return False
        return any(address in network for network in config.trusted_proxies)

    def is_https(request: Request) -> bool:
        if request.url.scheme == "https":
            return True
        peer = request.client.host if request.client else ""
        return (config.trust_proxy and _trusted(peer)
                and request.headers.get("x-forwarded-proto", "").split(",")[0].strip() == "https")

    def secure_cookie(request: Request) -> bool:
        return config.cookie_secure == "true" or (config.cookie_secure == "auto" and is_https(request))

    def cookie_name(request: Request) -> str:
        return SECURE_COOKIE if secure_cookie(request) else COOKIE

    def token(request: Request) -> str | None:
        return request.cookies.get(cookie_name(request))

    def session(request: Request):
        return sessions.get(token(request))

    def same_origin(request: Request) -> bool:
        """Browsers send Origin on every POST/PATCH/DELETE: refuse one from another site."""
        origin = request.headers.get("origin")
        if not origin:
            return True
        return urlsplit(origin).netloc == request.headers.get("host", "")

    def api_guard(request: Request):
        """The session of an API call, or the error response."""
        current = session(request)
        if current is None:
            return None, JSONResponse({"error": "Session expirée, reconnecte-toi."}, 401, headers=ADMIN_HEADERS)
        if request.method != "GET" and (not same_origin(request)
                                        or not check_csrf(config, token(request), request.headers.get("x-csrf", ""))):
            return None, JSONResponse({"error": "Requête refusée (jeton CSRF)."}, 403, headers=ADMIN_HEADERS)
        return current, None

    def safe_next(value: str) -> str:
        ok = (value.startswith("/") and not value.startswith("//") and "\\" not in value
              and not any(ord(c) < 32 or ord(c) == 127 for c in value))
        return value if ok else "/"

    def site_json(site) -> dict:
        return {"name": site.name, "visibility": site.visibility, "url": site.url, "files": site.files,
                "size": site.size, "updated": site.updated, "password": passwords.get(site.name) or ""}

    def error(message: str, status: int = 400) -> JSONResponse:
        return JSONResponse({"error": message}, status, headers=ADMIN_HEADERS)

    async def save_upload(upload) -> Path:
        """The uploaded file, copied to /data/tmp with the size limit enforced."""
        if not isinstance(upload, UploadFile) or not upload.filename:
            raise SiteError("Aucun fichier reçu.")
        limit = config.max_upload_mb * 1024 * 1024
        target = config.tmp / f"upload-{uuid.uuid4().hex}"
        written = 0
        with open(target, "wb") as out:
            while chunk := await upload.read(1024 * 1024):
                written += len(chunk)
                if written > limit:
                    out.close()
                    target.unlink(missing_ok=True)
                    raise SiteError(f"Fichier trop gros ({config.max_upload_mb} Mo max).")
                out.write(chunk)
        return target

    async def read_form(request: Request):
        length = request.headers.get("content-length")
        if length and length.isdigit() and int(length) > config.max_upload_mb * 1024 * 1024 + 65536:
            raise SiteError(f"Fichier trop gros ({config.max_upload_mb} Mo max).")
        return await request.form(max_files=1, max_fields=10)

    # ---- pages ----
    async def home(request: Request) -> Response:
        current = session(request)
        if current is None:
            return HTMLResponse(pages.login(config.title, "/", None), headers=ADMIN_HEADERS)
        return HTMLResponse(pages.admin(config.title, current.user, csrf_token(config, token(request)),
                                        config.max_upload_mb), headers=ADMIN_HEADERS)

    async def login_page(request: Request) -> Response:
        if session(request) is not None:
            return RedirectResponse(safe_next(request.query_params.get("next", "/")), 303)
        return HTMLResponse(pages.login(config.title, safe_next(request.query_params.get("next", "/")), None),
                            headers=ADMIN_HEADERS)

    async def login(request: Request) -> Response:
        form = await request.form(max_files=0, max_fields=5)
        user, password = str(form.get("user", ""))[:200], str(form.get("password", ""))[:1024]
        next_url = safe_next(str(form.get("next", "/")))
        client = client_ip(request)
        if not same_origin(request):
            return HTMLResponse(pages.login(config.title, next_url, "Requête refusée."), 403, headers=ADMIN_HEADERS)
        if throttle.blocked(client):
            return HTMLResponse(pages.login(config.title, next_url, "Trop d’essais, réessaie dans 15 minutes."),
                                429, headers=ADMIN_HEADERS)
        if not users.check(user, password):
            throttle.failed(client)
            print(f"pagedrop: failed login for {user!r} from {client}", flush=True)
            return HTMLResponse(pages.login(config.title, next_url, "Identifiants incorrects."), 401,
                                headers=ADMIN_HEADERS)
        throttle.succeeded(client)
        response = RedirectResponse(next_url, 303)
        response.set_cookie(cookie_name(request), sessions.create(user), max_age=config.session_days * 86400, path="/",
                            httponly=True, samesite="lax", secure=secure_cookie(request))
        return response

    async def logout(request: Request) -> Response:
        form = await request.form(max_files=0, max_fields=5)
        if same_origin(request) and token(request) and check_csrf(config, token(request), str(form.get("csrf", ""))):
            sessions.revoke(token(request))
        response = RedirectResponse("/", 303)
        response.delete_cookie(cookie_name(request), path="/", httponly=True, samesite="lax", secure=secure_cookie(request))
        return response

    # ---- API ----
    async def list_sites(request: Request) -> Response:
        _, refused = api_guard(request)
        if refused:
            return refused
        return JSONResponse({"sites": [site_json(s) for s in sites.list()]}, headers=ADMIN_HEADERS)

    async def create_site(request: Request) -> Response:
        _, refused = api_guard(request)
        if refused:
            return refused
        source = None
        try:
            form = await read_form(request)
            upload = form.get("file")
            password = check_password(str(form.get("password", "")))
            existed = sites.find(check_name(str(form.get("name", ""))))
            source = await save_upload(upload)
            site = sites.install(str(form.get("name", "")), str(form.get("visibility", "private")),
                                 upload.filename, source, replace=form.get("replace") == "1")
            if password or not existed:  # replacing a page's content keeps its password unless a new one is given
                passwords.set(site.name, password)
        except (SiteError, PasswordError) as problem:
            return error(str(problem))
        finally:
            if source is not None:
                source.unlink(missing_ok=True)
        return JSONResponse({"site": site_json(site)}, 201, headers=ADMIN_HEADERS)

    async def replace_content(request: Request) -> Response:
        _, refused = api_guard(request)
        if refused:
            return refused
        name = request.path_params["name"]
        visibility = sites.find(name) if _valid(name) else None
        if not visibility:
            return error("Cette page n’existe pas.", 404)
        source = None
        try:
            form = await read_form(request)
            upload = form.get("file")
            source = await save_upload(upload)
            site = sites.install(name, visibility, upload.filename, source, replace=True)
        except SiteError as problem:
            return error(str(problem))
        finally:
            if source is not None:
                source.unlink(missing_ok=True)
        return JSONResponse({"site": site_json(site)}, headers=ADMIN_HEADERS)

    async def update_site(request: Request) -> Response:
        _, refused = api_guard(request)
        if refused:
            return refused
        name = request.path_params["name"]
        try:
            body = await request.json()
            if not isinstance(body, dict):
                raise ValueError
        except ValueError:
            return error("Requête invalide.")
        try:
            password = check_password(str(body["password"])) if "password" in body else None
            if "visibility" in body:
                sites.move(name, str(body["visibility"]))
            if "name" in body:
                sites.rename(name, str(body["name"]))
                passwords.rename(check_name(name), check_name(str(body["name"])))
                name = check_name(str(body["name"]))
            if password is not None:
                if not sites.find(check_name(name)):
                    raise SiteError(f"« {name} » n'existe pas.")
                passwords.set(name, password)
        except (SiteError, PasswordError) as problem:
            return error(str(problem))
        site = next(s for s in sites.list() if s.name == name)
        return JSONResponse({"site": site_json(site)}, headers=ADMIN_HEADERS)

    async def delete_site(request: Request) -> Response:
        _, refused = api_guard(request)
        if refused:
            return refused
        try:
            sites.delete(request.path_params["name"])
            passwords.forget(check_name(request.path_params["name"]))
        except SiteError as problem:
            return error(str(problem))
        return JSONResponse({"ok": True}, headers=ADMIN_HEADERS)

    # ---- hosted pages ----
    async def serve(request: Request) -> Response:
        visibility = request.url.path.split("/", 2)[1]
        name = request.path_params["name"]
        path = request.path_params.get("path", "")
        private = visibility == "private"
        logged_in = session(request) is not None
        if private and not logged_in:
            return RedirectResponse("/login?next=" + quote(request.url.path, safe="/"), 303)
        if "path" not in request.path_params:
            # /public/name -> /public/name/ so that the page's relative links (style.css, img/...) resolve
            if sites.resolve(visibility, name, "") is None:
                return not_found()
            return RedirectResponse(f"/{visibility}/{name}/", 308)
        cookie = request.cookies.get(page_cookie(name, secure_cookie(request)))
        if not logged_in and sites.resolve(visibility, name, "") is not None and not passwords.unlocked(name, cookie):
            return unlock_page(request, None, 401)
        file = sites.resolve(visibility, name, path)
        if file is None:
            return not_found()
        locked = passwords.get(name) is not None
        headers = {**SECURITY_HEADERS, "Cache-Control": "private, no-cache" if private or locked else "no-cache"}
        if config.sandbox_public and not private:
            # an opaque origin: the page's scripts run, but cannot read the admin page or act as the logged-in user
            headers["Content-Security-Policy"] = PUBLIC_SANDBOX
            headers["Access-Control-Allow-Origin"] = "*"  # so its fetch() of its own files still works
        response = FileResponse(file, headers=headers)
        if response.media_type and response.media_type.startswith("text/") and "charset" not in response.media_type:
            response.headers["content-type"] = f"{response.media_type}; charset=utf-8"
        return response

    def unlock_page(request: Request, message: str | None, status: int) -> Response:
        return HTMLResponse(pages.unlock(config.title, request.path_params["name"], request.url.path, message),
                            status, headers=ADMIN_HEADERS)

    async def unlock(request: Request) -> Response:
        """The password form of a page posts back to the page's own URL."""
        visibility = request.url.path.split("/", 2)[1]
        name = request.path_params["name"]
        if sites.resolve(visibility, name, "") is None or passwords.get(name) is None:
            return not_found()
        form = await request.form(max_files=0, max_fields=5)
        client = client_ip(request)
        key = f"{client} {name}"
        if not same_origin(request):
            return unlock_page(request, "Requête refusée.", 403)
        if unlock_throttle.blocked(key):
            return unlock_page(request, "Trop d’essais, réessaie dans 15 minutes.", 429)
        if not passwords.check(name, str(form.get("password", ""))[:1024]):
            unlock_throttle.failed(key)
            print(f"pagedrop: wrong password for page {name!r} from {client}", flush=True)
            return unlock_page(request, "Mot de passe incorrect.", 401)
        unlock_throttle.succeeded(key)
        response = RedirectResponse(request.url.path, 303)
        response.set_cookie(page_cookie(name, secure_cookie(request)), passwords.token(name),
                            max_age=config.session_days * 86400, path="/", httponly=True, samesite="lax",
                            secure=secure_cookie(request))
        return response

    def not_found() -> Response:
        return HTMLResponse(pages.not_found(config.title), 404, headers={**SECURITY_HEADERS, "Cache-Control": "no-cache"})

    async def robots(request: Request) -> Response:
        return PlainTextResponse("User-agent: *\nDisallow: /\n")

    async def healthz(request: Request) -> Response:
        return PlainTextResponse("ok")

    return Starlette(routes=[
        Route("/", home),
        Route("/login", login_page, methods=["GET"]),
        Route("/login", login, methods=["POST"]),
        Route("/logout", logout, methods=["POST"]),
        Route("/api/sites", list_sites, methods=["GET"]),
        Route("/api/sites", create_site, methods=["POST"]),
        Route("/api/sites/{name}", update_site, methods=["PATCH"]),
        Route("/api/sites/{name}", delete_site, methods=["DELETE"]),
        Route("/api/sites/{name}/content", replace_content, methods=["POST"]),
        Route("/public/{name}", serve, methods=["GET", "HEAD"]),
        Route("/public/{name}/{path:path}", serve, methods=["GET", "HEAD"]),
        Route("/public/{name}/{path:path}", unlock, methods=["POST"]),
        Route("/private/{name}", serve, methods=["GET", "HEAD"]),
        Route("/private/{name}/{path:path}", serve, methods=["GET", "HEAD"]),
        Route("/private/{name}/{path:path}", unlock, methods=["POST"]),
        Route("/robots.txt", robots),
        Route("/healthz", healthz),
    ])


def _valid(name: str) -> bool:
    try:
        check_name(name)
        return True
    except SiteError:
        return False

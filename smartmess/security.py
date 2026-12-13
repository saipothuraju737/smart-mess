"""Security headers, safe error pages and request helpers shared by the whole app."""
import logging
import os

from flask import jsonify, request
from flask_wtf.csrf import CSRFError
from werkzeug.exceptions import HTTPException
from werkzeug.middleware.proxy_fix import ProxyFix

log = logging.getLogger("smartmess.security")

CSP = "; ".join(["default-src 'self'", "script-src 'self'", "style-src 'self' 'unsafe-inline'", "img-src 'self' data:",
                 "font-src 'self'", "connect-src 'self'", "media-src 'self'", "object-src 'none'", "base-uri 'none'",
                 "form-action 'self'", "frame-ancestors 'none'"])
MESSAGES = {400: "The request was not valid.", 401: "Please log in.", 403: "You are not allowed to do that.", 404: "Not found.",
            405: "That action is not allowed here.", 413: "The file is too large (2 MB maximum).",
            429: "Too many attempts. Please wait a few minutes and try again.", 500: "Something went wrong on our side. Please try again."}


def _no_nul(value):
    """PostgreSQL refuses the NUL character in text, which would otherwise crash the request."""
    if isinstance(value, str):
        return value.replace("\x00", "")
    if isinstance(value, list):
        return [_no_nul(v) for v in value]
    if isinstance(value, dict):
        return {_no_nul(k): _no_nul(v) for k, v in value.items()}
    return value


def body():
    """The JSON body as a dict, with NUL characters removed. Anything else (a list, text, nothing) counts as an empty object."""
    data = request.get_json(silent=True)
    return _no_nul(data) if isinstance(data, dict) else {}


def weak_secret(value):
    """Too short, an obvious placeholder, or made of very few different characters (like 'xxxxxxxx...')."""
    return not value or len(value) < 32 or value.lower().startswith(("change-me", "changeme")) or len(set(value)) < 8


def add_headers(response):
    h = response.headers
    h["Content-Security-Policy"] = CSP
    h["X-Content-Type-Options"] = "nosniff"
    h["X-Frame-Options"] = "DENY"
    h["Referrer-Policy"] = "same-origin"
    h["Permissions-Policy"] = "camera=(self), microphone=(), geolocation=(), payment=()"
    h["Cross-Origin-Opener-Policy"] = "same-origin"
    if request.is_secure:
        h["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
    if request.path.startswith("/api/") or response.mimetype in ("text/html", "application/json"):
        h["Cache-Control"] = "no-store"        # private pages and data must not sit in a shared browser's cache
    return response


def fail(code, message=None):
    text = message or MESSAGES.get(code, MESSAGES[500])
    if request.path.startswith("/api/"):
        return jsonify(ok=False, error=text), code
    return f"<!doctype html><meta charset=utf-8><title>{code}</title><body style='font:16px system-ui;padding:2rem'><h1>{code}</h1><p>{text}</p><p><a href='/'>Home</a></p>", code


def init_security(app):
    proxies = int(os.getenv("TRUSTED_PROXIES", "0") or 0)
    if proxies:  # only trust forwarded headers when the host really sits behind this many proxies
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=proxies, x_proto=proxies, x_host=proxies)
    app.after_request(add_headers)

    @app.before_request
    def refuse_nul_bytes():
        query = request.query_string.decode("latin-1").lower()
        if "\x00" in query or "%00" in query or "%00" in request.path.lower() or "\x00" in request.path:
            return fail(400)

    @app.errorhandler(CSRFError)
    def csrf_failed(exc):
        log.warning("CSRF rejected on %s", request.path)
        return fail(400, "Your session expired or the page is out of date. Reload the page and try again.")

    @app.errorhandler(HTTPException)
    def http_error(exc):
        return fail(exc.code or 500)

    @app.errorhandler(Exception)
    def unexpected(exc):
        app.logger.exception("Unhandled error on %s", request.path)   # details go to the server log, never to the user
        return fail(500)

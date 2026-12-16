from flask import jsonify, request
from werkzeug.exceptions import HTTPException

from .extensions import db


class ApiError(Exception):
    def __init__(self, status, code, message, fields=None, extra=None):
        super().__init__(message)
        self.status, self.code, self.message, self.fields = status, code, message, fields or {}
        self.extra = extra if isinstance(extra, dict) else None


def _payload(status, code, message, fields=None, extra=None):
    body = {"error": {"code": code, "message": message}}
    if fields:
        body["error"]["fields"] = fields
    if extra:
        for k, v in extra.items():
            if k != "error":
                body[k] = v
    return jsonify(body), status


def register_error_handlers(app):
    @app.errorhandler(ApiError)
    def api_error(e):
        db.session.rollback()
        return _payload(e.status, e.code, e.message, e.fields, e.extra)

    @app.errorhandler(HTTPException)
    def http_error(e):
        if request.path.startswith("/api/"):
            return _payload(e.code, e.name.lower().replace(" ", "_"), e.description)
        return e

    @app.errorhandler(Exception)
    def unexpected(e):
        db.session.rollback()
        app.logger.exception("Unhandled error on %s %s", request.method, request.path)
        return _payload(500, "server_error", "Something went wrong. The error was logged.")

import os
from datetime import timedelta
from pathlib import Path

from flask import Flask

from . import models  # noqa: F401  (registers tables)
from .auth import init_auth
from .db import db, migrate
from .ml.train import train
from .security import init_security, weak_secret
from .routes import api

DEFAULT_CSV = Path(__file__).resolve().parent.parent / "data" / "mess_log.csv"


def create_app(csv_path=DEFAULT_CSV, database_url=None, config=None):
    app = Flask(__name__, static_folder="static", static_url_path="")
    app.config["CSV_PATH"] = csv_path
    app.extensions["models"] = train(csv_path)
    app.config["MAX_CONTENT_LENGTH"] = 2 * 1024 * 1024
    app.register_blueprint(api)
    init_security(app)
    url = database_url or os.getenv("DATABASE_URL")
    if url:  # optional until login is built; the current screens use the CSV
        for prefix in ("postgres://", "postgresql://"):
            if url.startswith(prefix):
                url = "postgresql+psycopg://" + url[len(prefix):]
        app.config["SQLALCHEMY_DATABASE_URI"] = url
        secret = os.getenv("SECRET_KEY")
        if not (config or {}).get("SECRET_KEY") and weak_secret(secret):
            raise RuntimeError("SECRET_KEY must be set to a random value of at least 32 characters "
                               "(generate one with: python -c \"import secrets; print(secrets.token_hex(32))\")")
        secure = os.getenv("COOKIES_SECURE", "1") == "1"
        app.config.update(SECRET_KEY=secret, SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE="Lax", SESSION_COOKIE_SECURE=secure,
                          SESSION_COOKIE_NAME="__Host-session" if secure else "session",
                          PERMANENT_SESSION_LIFETIME=timedelta(hours=8),
                          RATELIMIT_STORAGE_URI=os.getenv("RATELIMIT_STORAGE_URI", "memory://"))
        app.config.update(config or {})
        db.init_app(app)
        migrate.init_app(app, db)
        init_auth(app)
        from .students import bp as students_bp
        app.register_blueprint(students_bp)
        from .attendance import bp as attendance_bp
        app.register_blueprint(attendance_bp)
        from .menus import bp as menus_bp
        app.register_blueprint(menus_bp)
        from .demand import bp as demand_bp
        app.register_blueprint(demand_bp)
        from .recommendations import bp as recommendations_bp
        app.register_blueprint(recommendations_bp)
        from .waste import bp as waste_bp
        app.register_blueprint(waste_bp)
        from .analytics import bp as analytics_bp
        app.register_blueprint(analytics_bp)
        from .profile import bp as profile_bp
        app.register_blueprint(profile_bp)
        from .auth import csrf
        csrf.exempt(app.view_functions["api.predict"])
    else:
        app.config.update(SECRET_KEY=os.urandom(24), **(config or {}))
    return app

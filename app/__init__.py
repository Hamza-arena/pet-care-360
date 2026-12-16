from pathlib import Path

from dotenv import load_dotenv
from flask import Flask, jsonify, render_template, request

from .config import Config
from .extensions import csrf, db, migrate


BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")


def create_app(config_object=None):
    app = Flask(__name__, instance_relative_config=True)
    app.config.from_object(config_object or Config)
    Path(app.instance_path).mkdir(parents=True, exist_ok=True)

    db.init_app(app)
    migrate.init_app(app, db, directory=str(BASE_DIR / "migrations"))
    csrf.init_app(app)

    from . import models  # noqa: F401 - register models with SQLAlchemy
    from .auth import auth_bp
    from .admin import admin_bp
    from .api import api_bp
    from .cli import register_cli
    from .public import public_bp
    from .services.geocoding import build_geocoding_service

    app.extensions["geocoding_service"] = build_geocoding_service(app)

    app.register_blueprint(auth_bp)
    app.register_blueprint(admin_bp)
    app.register_blueprint(api_bp)
    app.register_blueprint(public_bp)
    register_cli(app)

    @app.get("/healthz")
    def healthz():
        return jsonify(status="ok")

    @app.context_processor
    def inject_map_config():
        return {
            "map_style_url": app.config["MAP_STYLE_URL"],
            "map_api_key": app.config.get("MAPTILER_API_KEY", ""),
            "map_attribution": app.config.get("MAP_ATTRIBUTION") or Config.MAP_ATTRIBUTION,
            "highlight_count": app.config.get("HIGHLIGHT_COUNT", 3),
            "static_asset_version": app.config.get("STATIC_ASSET_VERSION", "dev"),
        }

    @app.errorhandler(404)
    def not_found(error):
        if request.accept_mimetypes.best == "application/json":
            return jsonify(error="not_found"), 404
        return render_template("errors/404.html"), 404

    return app

"""InvoiceParsed Flask API — application factory and entrypoint.

Run locally:
    cd backend
    python -m venv .venv && source .venv/bin/activate
    pip install -r requirements.txt
    flask --app app run --debug        # or: python app.py
"""
import os

from flask import Flask, jsonify
from flask_cors import CORS
from werkzeug.exceptions import RequestEntityTooLarge
from werkzeug.middleware.proxy_fix import ProxyFix

import config_checks
from config import Config
from extensions import db, limiter, migrate
from json_provider import DecimalJSONProvider
from plans import PLAN_ORDER, PLANS
from routes import (
    accounting_bp,
    analytics_bp,
    anomaly_bp,
    approval_bp,
    assistant_bp,
    auth_bp,
    billing_bp,
    category_bp,
    demo_bp,
    extract_bp,
    goods_receipt_bp,
    inbound_bp,
    keys_bp,
    match_bp,
    organization_bp,
    payment_bp,
    performance_bp,
    purchase_order_bp,
    reconciliation_bp,
    supplier_bp,
    support_bp,
    tax_bp,
    validation_bp,
    webhook_bp,
)


def _init_sentry(config_class) -> None:
    """Start Sentry error monitoring if a DSN is configured (no-op otherwise)."""
    dsn = getattr(config_class, "SENTRY_DSN", "")
    if not dsn:
        return
    import sentry_sdk
    from sentry_sdk.integrations.flask import FlaskIntegration

    sentry_sdk.init(
        dsn=dsn,
        integrations=[FlaskIntegration()],
        environment=getattr(config_class, "SENTRY_ENVIRONMENT", "production"),
        traces_sample_rate=getattr(config_class, "SENTRY_TRACES_SAMPLE_RATE", 0.0),
        send_default_pii=False,  # don't ship user emails/IPs to Sentry
    )


def create_app(config_class=Config) -> Flask:
    _init_sentry(config_class)

    app = Flask(__name__)
    # Serialize Decimal as an exact decimal string rather than letting it reach
    # a JS client as an IEEE-754 double. See json_provider.py.
    app.json = DecimalJSONProvider(app)
    app.config.from_object(config_class)

    # Behind reverse proxies: trust N hops of X-Forwarded-* so request.remote_addr
    # is the real client IP (correct rate-limiting) and URLs use the external
    # scheme/host. 1 = nginx only, 2 = Caddy → nginx (TLS), 0 = none.
    hops = int(app.config.get("PROXY_HOPS", 1))
    if hops:
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=hops, x_proto=hops, x_host=hops)

    # Surface settings that are fine locally but break in production, at boot
    # and in the container logs, rather than days later in a customer's inbox.
    config_checks.check(config_class)

    db.init_app(app)
    # Alembic. Gives `flask db migrate` / `flask db upgrade` and is what keeps a
    # database holding real rows in step with the models.
    migrate.init_app(app, db)

    # Rate limiting. Config keys (RATELIMIT_*) are read by Flask-Limiter directly.
    limiter.init_app(app)

    # Allow the React frontend (configurable origins) to call the API.
    origins = [o.strip() for o in app.config["FRONTEND_ORIGIN"].split(",") if o.strip()]
    CORS(app, resources={r"/api/*": {"origins": origins}}, supports_credentials=True)

    os.makedirs(app.config["UPLOAD_DIR"], exist_ok=True)

    app.register_blueprint(auth_bp)
    app.register_blueprint(extract_bp)
    app.register_blueprint(demo_bp)
    app.register_blueprint(billing_bp)
    app.register_blueprint(keys_bp)
    app.register_blueprint(organization_bp)
    app.register_blueprint(webhook_bp)
    app.register_blueprint(supplier_bp)
    app.register_blueprint(purchase_order_bp)
    app.register_blueprint(match_bp)
    app.register_blueprint(goods_receipt_bp)
    app.register_blueprint(approval_bp)
    app.register_blueprint(payment_bp)
    app.register_blueprint(tax_bp)
    app.register_blueprint(analytics_bp)
    app.register_blueprint(anomaly_bp)
    app.register_blueprint(performance_bp)
    app.register_blueprint(category_bp)
    app.register_blueprint(inbound_bp)
    app.register_blueprint(validation_bp)
    app.register_blueprint(assistant_bp)
    app.register_blueprint(accounting_bp)
    app.register_blueprint(reconciliation_bp)
    app.register_blueprint(support_bp)

    # Flask-Admin at /admin (no-op unless ADMIN_USER/ADMIN_PASSWORD are set).
    from admin import init_admin
    init_admin(app)

    @app.get("/api/health")
    def health():
        return jsonify({"status": "ok", "openai_configured": bool(app.config["OPENAI_API_KEY"])})

    @app.get("/api/plans")
    def plans():
        return jsonify({"plans": PLANS, "order": PLAN_ORDER})

    @app.errorhandler(RequestEntityTooLarge)
    def too_large(_e):
        return jsonify({"error": "File exceeds the 10MB limit."}), 413

    @app.errorhandler(429)
    def rate_limited(e):
        return jsonify({
            "error": "Too many requests. Please slow down and try again shortly.",
            "code": "RATE_LIMITED",
            "detail": str(getattr(e, "description", "")),
        }), 429

    @app.errorhandler(404)
    def not_found(_e):
        return jsonify({"error": "Not found."}), 404

    # Dev/test convenience only; the deploy applies migrations instead. See the
    # AUTO_CREATE_TABLES note in config.py for why create_all() is not enough
    # for a database with real data in it.
    if app.config.get("AUTO_CREATE_TABLES", True):
        with app.app_context():
            db.create_all()

    return app


if __name__ == "__main__":
    create_app().run(host="127.0.0.1", port=5000, debug=True)

# NOTE: no module-level `app = create_app()`. create_app() connects to the
# database (create_all), so building one at import time would mean that merely
# importing this module — as the test suite and any tooling does — connects to
# whatever DATABASE_URL happens to point at. With the database now running as a
# container ("db"), that import would fail on the host and take the whole test
# suite with it. The real entrypoints each build their own:
#   • gunicorn / production → wsgi.py calls create_app()
#   • python app.py         → the __main__ block above
#   • flask --app app run   → the Flask CLI discovers the create_app factory

"""Route blueprints for the InvoiceParsed API."""
from .accounting_routes import accounting_bp
from .analytics_routes import analytics_bp
from .anomaly_routes import anomaly_bp
from .approval_routes import approval_bp
from .assistant_routes import assistant_bp
from .auth_routes import auth_bp
from .billing_routes import billing_bp
from .category_routes import category_bp
from .demo_routes import demo_bp
from .extract_routes import extract_bp
from .goods_receipt_routes import goods_receipt_bp
from .inbound_routes import inbound_bp
from .keys_routes import keys_bp
from .match_routes import match_bp
from .organization_routes import organization_bp
from .payment_routes import payment_bp
from .performance_routes import performance_bp
from .purchase_order_routes import purchase_order_bp
from .reconciliation_routes import reconciliation_bp
from .supplier_routes import supplier_bp
from .support_routes import support_bp
from .tax_routes import tax_bp
from .validation_routes import validation_bp
from .webhook_routes import webhook_bp

__all__ = [
    "accounting_bp",
    "analytics_bp",
    "anomaly_bp",
    "approval_bp",
    "assistant_bp",
    "auth_bp",
    "billing_bp",
    "category_bp",
    "demo_bp",
    "extract_bp",
    "goods_receipt_bp",
    "inbound_bp",
    "keys_bp",
    "match_bp",
    "organization_bp",
    "payment_bp",
    "performance_bp",
    "reconciliation_bp",
    "purchase_order_bp",
    "supplier_bp",
    "support_bp",
    "tax_bp",
    "validation_bp",
    "webhook_bp",
]

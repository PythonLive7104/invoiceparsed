"""denormalize subtotal and tax onto extractions (P4.1)

Two nullable columns, plus a backfill.

Both figures were readable only by parsing each document's stored JSON, which
meant "how much tax did we pay last quarter" could not be answered in SQL at
all — and the brief is explicit that reporting figures are computed in SQL,
never by a model. One row at a time in Python is how a reporting page becomes
a thirty-second page.

The backfill reads the payload for existing rows. It is written defensively on
purpose: a migration that raises halfway through leaves a database nobody can
reason about, so an unreadable payload is skipped and the columns stay NULL,
which is exactly what they mean — "this document did not say". `tax.py` still
falls back to the payload, so a skipped row loses nothing but the aggregate.

Batched rather than loaded in one go, because the table this runs against is
the largest in the schema and the deploy machine is small.

Statements are excluded: a closing balance is not a supply, and writing its
figures here would make it appear in a tax report as though it were.
"""
import json

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = '9d6f2ab7c418'
down_revision = '7b41ca0e92d5'
branch_labels = None
depends_on = None

BATCH = 500


def _decimal(value):
    """Money out of a payload, as something the column will accept.

    The payload stores amounts as decimal STRINGS (see json_provider.py) on
    rows written after that change and as JSON numbers on older ones, so both
    have to be handled. Anything else is treated as absent.
    """
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return str(value)
    if isinstance(value, str) and value.strip():
        try:
            float(value)
        except ValueError:
            return None
        return value.strip()
    return None


def upgrade():
    with op.batch_alter_table('extractions', schema=None) as batch_op:
        batch_op.add_column(sa.Column('subtotal', sa.Numeric(18, 4), nullable=True))
        batch_op.add_column(sa.Column('tax_total', sa.Numeric(18, 4), nullable=True))

    bind = op.get_bind()
    extractions = sa.table(
        'extractions',
        sa.column('id', sa.String),
        sa.column('doc_type', sa.String),
        sa.column('data', sa.Text),
        sa.column('subtotal', sa.Numeric(18, 4)),
        sa.column('tax_total', sa.Numeric(18, 4)),
    )

    last_id = ''
    while True:
        rows = bind.execute(
            sa.select(extractions.c.id, extractions.c.data)
            .where(
                extractions.c.doc_type.in_(('invoice', 'receipt')),
                extractions.c.id > last_id,
            )
            .order_by(extractions.c.id)
            .limit(BATCH)
        ).fetchall()
        if not rows:
            break

        for row_id, payload in rows:
            last_id = row_id
            try:
                document = json.loads(payload or '')
            except (TypeError, ValueError):
                continue
            if not isinstance(document, dict):
                continue
            subtotal = _decimal(document.get('subtotal'))
            tax = _decimal(document.get('tax'))
            if subtotal is None and tax is None:
                continue
            bind.execute(
                extractions.update()
                .where(extractions.c.id == row_id)
                .values(subtotal=subtotal, tax_total=tax)
            )


def downgrade():
    with op.batch_alter_table('extractions', schema=None) as batch_op:
        batch_op.drop_column('tax_total')
        batch_op.drop_column('subtotal')

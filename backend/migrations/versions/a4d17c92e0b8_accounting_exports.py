"""accounting export batches (P5.1)

Four new tables, nothing to backfill and no columns on existing tables.

`accounting_export_items.live_key` carries the whole idempotency guarantee: a
UNIQUE index over a column that is `<record type>:<record id>` while the export
holding the record stands and NULL once it is voided or the record is reported
missing. A record can therefore be in at most one standing export, enforced by
the database rather than by code that checks first and writes second - so a
double-click or two racing requests cannot put one invoice in two files. The
second INSERT fails.

That relies on NULLs being distinct in a unique index, which is true on both
SQLite (development and tests) and PostgreSQL (production).

`accounting_exports.content` holds the file itself so a download returns what
was exported byte for byte. It is a TEXT column loaded lazily by the model: a
list of batches must not read a megabyte of CSV per row.

Named constraints throughout, so the downgrade works in SQLite batch mode as
well as on PostgreSQL.
"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = 'a4d17c92e0b8'
down_revision = 'f2c6d8a41b05'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        'accounting_settings',
        sa.Column('id', sa.String(), nullable=False),
        sa.Column('organization_id', sa.String(), nullable=False),
        sa.Column('default_account', sa.String(length=120), nullable=True),
        sa.Column('vat_code', sa.String(length=60), nullable=False,
                  server_default='VAT'),
        sa.Column('zero_code', sa.String(length=60), nullable=False,
                  server_default='No VAT'),
        sa.Column('updated_at', sa.DateTime(), nullable=True),
        sa.Column('updated_by_user_id', sa.String(), nullable=True),
        sa.ForeignKeyConstraint(['organization_id'], ['organizations.id'],
                                name='fk_accounting_settings_organization'),
        sa.ForeignKeyConstraint(['updated_by_user_id'], ['users.id'],
                                name='fk_accounting_settings_updated_by'),
        sa.PrimaryKeyConstraint('id', name='pk_accounting_settings'),
    )
    with op.batch_alter_table('accounting_settings', schema=None) as batch_op:
        batch_op.create_index(
            batch_op.f('ix_accounting_settings_organization_id'),
            ['organization_id'], unique=True,
        )

    op.create_table(
        'accounting_accounts',
        sa.Column('id', sa.String(), nullable=False),
        sa.Column('organization_id', sa.String(), nullable=False),
        sa.Column('category', sa.String(length=120), nullable=False),
        sa.Column('category_key', sa.String(length=120), nullable=False),
        sa.Column('account', sa.String(length=120), nullable=False),
        sa.ForeignKeyConstraint(['organization_id'], ['organizations.id'],
                                name='fk_accounting_accounts_organization'),
        sa.PrimaryKeyConstraint('id', name='pk_accounting_accounts'),
        sa.UniqueConstraint('organization_id', 'category_key',
                            name='uq_accounting_account_category'),
    )
    with op.batch_alter_table('accounting_accounts', schema=None) as batch_op:
        batch_op.create_index(
            batch_op.f('ix_accounting_accounts_organization_id'),
            ['organization_id'], unique=False,
        )

    op.create_table(
        'accounting_exports',
        sa.Column('id', sa.String(), nullable=False),
        sa.Column('organization_id', sa.String(), nullable=False),
        sa.Column('kind', sa.String(length=20), nullable=False),
        sa.Column('format', sa.String(length=20), nullable=False),
        sa.Column('status', sa.String(length=20), nullable=False),
        sa.Column('record_count', sa.Integer(), nullable=False),
        sa.Column('totals', sa.Text(), nullable=True),
        sa.Column('filename', sa.String(length=200), nullable=False),
        sa.Column('file_sha256', sa.String(length=64), nullable=False),
        sa.Column('content', sa.Text(), nullable=False),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.Column('created_by_user_id', sa.String(), nullable=True),
        sa.Column('confirmed_at', sa.DateTime(), nullable=True),
        sa.Column('confirmed_by_user_id', sa.String(), nullable=True),
        sa.Column('voided_at', sa.DateTime(), nullable=True),
        sa.Column('voided_by_user_id', sa.String(), nullable=True),
        sa.Column('void_reason', sa.String(length=300), nullable=True),
        sa.Column('reconciled_at', sa.DateTime(), nullable=True),
        sa.Column('reconcile_summary', sa.Text(), nullable=True),
        sa.ForeignKeyConstraint(['organization_id'], ['organizations.id'],
                                name='fk_accounting_exports_organization'),
        sa.ForeignKeyConstraint(['created_by_user_id'], ['users.id'],
                                name='fk_accounting_exports_created_by'),
        sa.ForeignKeyConstraint(['confirmed_by_user_id'], ['users.id'],
                                name='fk_accounting_exports_confirmed_by'),
        sa.ForeignKeyConstraint(['voided_by_user_id'], ['users.id'],
                                name='fk_accounting_exports_voided_by'),
        sa.PrimaryKeyConstraint('id', name='pk_accounting_exports'),
    )
    with op.batch_alter_table('accounting_exports', schema=None) as batch_op:
        batch_op.create_index(
            batch_op.f('ix_accounting_exports_organization_id'),
            ['organization_id'], unique=False,
        )
        batch_op.create_index(
            batch_op.f('ix_accounting_exports_status'), ['status'], unique=False,
        )
        batch_op.create_index(
            batch_op.f('ix_accounting_exports_created_at'), ['created_at'],
            unique=False,
        )

    op.create_table(
        'accounting_export_items',
        sa.Column('id', sa.String(), nullable=False),
        sa.Column('export_id', sa.String(), nullable=False),
        sa.Column('organization_id', sa.String(), nullable=False),
        sa.Column('record_type', sa.String(length=20), nullable=False),
        sa.Column('record_id', sa.String(), nullable=False),
        sa.Column('ref', sa.String(length=200), nullable=True),
        sa.Column('counterparty', sa.String(length=200), nullable=True),
        sa.Column('amount', sa.Numeric(18, 4), nullable=True),
        sa.Column('currency', sa.String(length=10), nullable=True),
        sa.Column('status', sa.String(length=20), nullable=False),
        sa.Column('live_key', sa.String(length=80), nullable=True),
        sa.ForeignKeyConstraint(['export_id'], ['accounting_exports.id'],
                                name='fk_accounting_items_export'),
        sa.ForeignKeyConstraint(['organization_id'], ['organizations.id'],
                                name='fk_accounting_items_organization'),
        sa.PrimaryKeyConstraint('id', name='pk_accounting_export_items'),
    )
    with op.batch_alter_table('accounting_export_items', schema=None) as batch_op:
        batch_op.create_index(
            batch_op.f('ix_accounting_export_items_export_id'),
            ['export_id'], unique=False,
        )
        batch_op.create_index(
            batch_op.f('ix_accounting_export_items_organization_id'),
            ['organization_id'], unique=False,
        )
        batch_op.create_index(
            batch_op.f('ix_accounting_export_items_status'),
            ['status'], unique=False,
        )
        batch_op.create_index(
            'ix_accounting_item_record', ['record_type', 'record_id'],
            unique=False,
        )
        # The idempotency guarantee. See the module docstring.
        batch_op.create_index(
            batch_op.f('ix_accounting_export_items_live_key'),
            ['live_key'], unique=True,
        )


def downgrade():
    with op.batch_alter_table('accounting_export_items', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_accounting_export_items_live_key'))
        batch_op.drop_index('ix_accounting_item_record')
        batch_op.drop_index(batch_op.f('ix_accounting_export_items_status'))
        batch_op.drop_index(batch_op.f('ix_accounting_export_items_organization_id'))
        batch_op.drop_index(batch_op.f('ix_accounting_export_items_export_id'))
    op.drop_table('accounting_export_items')

    with op.batch_alter_table('accounting_exports', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_accounting_exports_created_at'))
        batch_op.drop_index(batch_op.f('ix_accounting_exports_status'))
        batch_op.drop_index(batch_op.f('ix_accounting_exports_organization_id'))
    op.drop_table('accounting_exports')

    with op.batch_alter_table('accounting_accounts', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_accounting_accounts_organization_id'))
    op.drop_table('accounting_accounts')

    with op.batch_alter_table('accounting_settings', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_accounting_settings_organization_id'))
    op.drop_table('accounting_settings')

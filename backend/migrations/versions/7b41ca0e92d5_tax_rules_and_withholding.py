"""tax rules, VAT settings and withholding tax at source (P2.9)

Two new tables and a handful of columns.

Every NOT NULL column added to a populated table carries a `server_default`.
Without one, Postgres refuses the ALTER outright on any table that already has
rows — which `extractions` and `suppliers` certainly do — and the deployment
fails after the code is already running. The defaults are left in place rather
than dropped afterwards: they match the model defaults, so a row inserted by
anything that does not know about these columns still lands in a valid state.

The foreign key from `extractions.withholding_rule_id` to `tax_rules.id` is
named explicitly. An unnamed constraint cannot be dropped in SQLite batch
mode, so an anonymous one here would make the downgrade fail on the
development database while passing on Postgres.

`tax_rules` is created before the column that references it, and dropped
after, so the FK has something to point at in both directions.
"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = '7b41ca0e92d5'
down_revision = '2c03d209719a'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        'tax_settings',
        sa.Column('id', sa.String(), nullable=False),
        sa.Column('organization_id', sa.String(), nullable=False),
        sa.Column('expected_vat_rate', sa.Numeric(9, 4), nullable=True),
        sa.Column('vat_registered', sa.Boolean(), nullable=False,
                  server_default=sa.text('0')),
        sa.Column('tax_identification_number', sa.String(length=60), nullable=True),
        sa.Column('withholding_enabled', sa.Boolean(), nullable=False,
                  server_default=sa.text('0')),
        sa.Column('withholding_on_gross', sa.Boolean(), nullable=False,
                  server_default=sa.text('0')),
        sa.Column('remittance_day_of_month', sa.Integer(), nullable=False,
                  server_default='21'),
        sa.Column('updated_at', sa.DateTime(), nullable=True),
        sa.Column('updated_by_user_id', sa.String(), nullable=True),
        sa.ForeignKeyConstraint(['organization_id'], ['organizations.id'],
                                name='fk_tax_settings_organization'),
        sa.ForeignKeyConstraint(['updated_by_user_id'], ['users.id'],
                                name='fk_tax_settings_updated_by_user'),
        sa.PrimaryKeyConstraint('id', name='pk_tax_settings'),
    )
    with op.batch_alter_table('tax_settings', schema=None) as batch_op:
        batch_op.create_index(
            batch_op.f('ix_tax_settings_organization_id'),
            ['organization_id'], unique=True,
        )

    op.create_table(
        'tax_rules',
        sa.Column('id', sa.String(), nullable=False),
        sa.Column('organization_id', sa.String(), nullable=False),
        sa.Column('name', sa.String(length=120), nullable=False),
        sa.Column('rate', sa.Numeric(9, 4), nullable=False),
        sa.Column('category', sa.String(length=120), nullable=True),
        sa.Column('supplier_type', sa.String(length=20), nullable=True),
        sa.Column('supplier_id', sa.String(), nullable=True),
        sa.Column('minimum_amount', sa.Numeric(18, 4), nullable=True),
        sa.Column('priority', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('active', sa.Boolean(), nullable=False,
                  server_default=sa.text('1')),
        sa.Column('note', sa.String(length=300), nullable=True),
        sa.Column('created_at', sa.DateTime(), nullable=True),
        sa.Column('created_by_user_id', sa.String(), nullable=True),
        sa.Column('updated_at', sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(['organization_id'], ['organizations.id'],
                                name='fk_tax_rules_organization'),
        sa.ForeignKeyConstraint(['supplier_id'], ['suppliers.id'],
                                name='fk_tax_rules_supplier'),
        sa.ForeignKeyConstraint(['created_by_user_id'], ['users.id'],
                                name='fk_tax_rules_created_by_user'),
        sa.PrimaryKeyConstraint('id', name='pk_tax_rules'),
    )
    with op.batch_alter_table('tax_rules', schema=None) as batch_op:
        batch_op.create_index(
            batch_op.f('ix_tax_rules_organization_id'),
            ['organization_id'], unique=False,
        )
        batch_op.create_index(
            batch_op.f('ix_tax_rules_supplier_id'), ['supplier_id'], unique=False,
        )

    with op.batch_alter_table('extractions', schema=None) as batch_op:
        batch_op.add_column(sa.Column(
            'withholding_amount', sa.Numeric(18, 4), nullable=False,
            server_default='0',
        ))
        batch_op.add_column(sa.Column('withholding_rate', sa.Numeric(9, 4),
                                      nullable=True))
        batch_op.add_column(sa.Column('withholding_rule_id', sa.String(),
                                      nullable=True))
        batch_op.add_column(sa.Column('withholding_applied_at', sa.DateTime(),
                                      nullable=True))
        batch_op.add_column(sa.Column('withholding_applied_by_user_id',
                                      sa.String(), nullable=True))
        batch_op.add_column(sa.Column('withholding_remitted_at', sa.DateTime(),
                                      nullable=True))
        batch_op.add_column(sa.Column('withholding_remittance_reference',
                                      sa.String(length=200), nullable=True))
        batch_op.add_column(sa.Column('withholding_remitted_by_user_id',
                                      sa.String(), nullable=True))
        batch_op.create_index(
            batch_op.f('ix_extractions_withholding_remitted_at'),
            ['withholding_remitted_at'], unique=False,
        )
        batch_op.create_foreign_key(
            'fk_extractions_withholding_rule', 'tax_rules',
            ['withholding_rule_id'], ['id'],
        )
        batch_op.create_foreign_key(
            'fk_extractions_withholding_applied_by_user', 'users',
            ['withholding_applied_by_user_id'], ['id'],
        )
        batch_op.create_foreign_key(
            'fk_extractions_withholding_remitted_by_user', 'users',
            ['withholding_remitted_by_user_id'], ['id'],
        )

    with op.batch_alter_table('suppliers', schema=None) as batch_op:
        batch_op.add_column(sa.Column('tax_entity_type', sa.String(length=20),
                                      nullable=True))
        batch_op.add_column(sa.Column(
            'withholding_exempt', sa.Boolean(), nullable=False,
            server_default=sa.text('0'),
        ))
        batch_op.add_column(sa.Column('withholding_exempt_note',
                                      sa.String(length=300), nullable=True))


def downgrade():
    with op.batch_alter_table('suppliers', schema=None) as batch_op:
        batch_op.drop_column('withholding_exempt_note')
        batch_op.drop_column('withholding_exempt')
        batch_op.drop_column('tax_entity_type')

    with op.batch_alter_table('extractions', schema=None) as batch_op:
        batch_op.drop_constraint('fk_extractions_withholding_remitted_by_user',
                                 type_='foreignkey')
        batch_op.drop_constraint('fk_extractions_withholding_applied_by_user',
                                 type_='foreignkey')
        batch_op.drop_constraint('fk_extractions_withholding_rule',
                                 type_='foreignkey')
        batch_op.drop_index(batch_op.f('ix_extractions_withholding_remitted_at'))
        batch_op.drop_column('withholding_remitted_by_user_id')
        batch_op.drop_column('withholding_remittance_reference')
        batch_op.drop_column('withholding_remitted_at')
        batch_op.drop_column('withholding_applied_by_user_id')
        batch_op.drop_column('withholding_applied_at')
        batch_op.drop_column('withholding_rule_id')
        batch_op.drop_column('withholding_rate')
        batch_op.drop_column('withholding_amount')

    with op.batch_alter_table('tax_rules', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_tax_rules_supplier_id'))
        batch_op.drop_index(batch_op.f('ix_tax_rules_organization_id'))
    op.drop_table('tax_rules')

    with op.batch_alter_table('tax_settings', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_tax_settings_organization_id'))
    op.drop_table('tax_settings')

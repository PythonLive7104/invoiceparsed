"""spend categories and category rules (P1.9)

One new table and three nullable columns on `extractions`.

No backfill. Categorizing existing invoices is a deliberate act - the rules do
not exist yet when this runs, so there is nothing to apply - and
`categorization.recategorize` exists to be called from the settings screen
once an organization has written its mappings. A migration that invented
categories would be a migration that invented approval routing, since an
approval rule can match on category.

The foreign key from `extractions.category_rule_id` to `category_rules.id` is
named explicitly: an anonymous constraint cannot be dropped in SQLite batch
mode, so the downgrade would fail on the development database while passing on
Postgres. The table is created before the column that references it, and
dropped after.
"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = 'c3f8a7b25e14'
down_revision = 'b7e4d190c5a3'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        'category_rules',
        sa.Column('id', sa.String(), nullable=False),
        sa.Column('organization_id', sa.String(), nullable=False),
        sa.Column('category', sa.String(length=120), nullable=False),
        sa.Column('supplier_id', sa.String(), nullable=True),
        sa.Column('keyword', sa.String(length=120), nullable=True),
        sa.Column('priority', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('active', sa.Boolean(), nullable=False,
                  server_default=sa.text('1')),
        sa.Column('match_count', sa.Integer(), nullable=False,
                  server_default='0'),
        sa.Column('created_at', sa.DateTime(), nullable=True),
        sa.Column('created_by_user_id', sa.String(), nullable=True),
        sa.Column('updated_at', sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(['organization_id'], ['organizations.id'],
                                name='fk_category_rules_organization'),
        sa.ForeignKeyConstraint(['supplier_id'], ['suppliers.id'],
                                name='fk_category_rules_supplier'),
        sa.ForeignKeyConstraint(['created_by_user_id'], ['users.id'],
                                name='fk_category_rules_created_by'),
        sa.PrimaryKeyConstraint('id', name='pk_category_rules'),
    )
    with op.batch_alter_table('category_rules', schema=None) as batch_op:
        batch_op.create_index(
            batch_op.f('ix_category_rules_organization_id'),
            ['organization_id'], unique=False,
        )
        batch_op.create_index(
            batch_op.f('ix_category_rules_supplier_id'),
            ['supplier_id'], unique=False,
        )

    with op.batch_alter_table('extractions', schema=None) as batch_op:
        batch_op.add_column(sa.Column('category', sa.String(length=120),
                                      nullable=True))
        batch_op.add_column(sa.Column('category_source', sa.String(length=20),
                                      nullable=True))
        batch_op.add_column(sa.Column('category_rule_id', sa.String(),
                                      nullable=True))
        # Indexed because "spend by category" groups on it.
        batch_op.create_index(batch_op.f('ix_extractions_category'),
                              ['category'], unique=False)
        batch_op.create_foreign_key(
            'fk_extractions_category_rule', 'category_rules',
            ['category_rule_id'], ['id'],
        )


def downgrade():
    with op.batch_alter_table('extractions', schema=None) as batch_op:
        batch_op.drop_constraint('fk_extractions_category_rule',
                                 type_='foreignkey')
        batch_op.drop_index(batch_op.f('ix_extractions_category'))
        batch_op.drop_column('category_rule_id')
        batch_op.drop_column('category_source')
        batch_op.drop_column('category')

    with op.batch_alter_table('category_rules', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_category_rules_supplier_id'))
        batch_op.drop_index(batch_op.f('ix_category_rules_organization_id'))
    op.drop_table('category_rules')

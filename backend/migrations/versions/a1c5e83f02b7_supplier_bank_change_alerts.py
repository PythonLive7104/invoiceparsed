"""supplier bank-detail change alerts (P2.1b)

One new table. No columns on existing ones, so nothing to backfill and no
ADD COLUMN NOT NULL to get wrong.

Every constraint is named, because an anonymous one cannot be dropped in
SQLite batch mode and the downgrade would fail on the development database
while passing on Postgres.

The table holds MASKED values only — see the model. An audit trail of every
account number a supplier has ever had would be a second copy of the most
valuable data in the product, and this migration deliberately does not create
somewhere to put one.
"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = 'a1c5e83f02b7'
down_revision = '9d6f2ab7c418'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        'supplier_bank_changes',
        sa.Column('id', sa.String(), nullable=False),
        sa.Column('organization_id', sa.String(), nullable=False),
        sa.Column('supplier_id', sa.String(), nullable=False),
        sa.Column('changed_by_user_id', sa.String(), nullable=True),
        sa.Column('changed_at', sa.DateTime(), nullable=False),
        sa.Column('field', sa.String(length=40), nullable=False),
        sa.Column('old_masked', sa.String(length=60), nullable=True),
        sa.Column('new_masked', sa.String(length=60), nullable=True),
        sa.Column('source', sa.String(length=20), nullable=False,
                  server_default='user'),
        sa.Column('notified_at', sa.DateTime(), nullable=True),
        sa.Column('notified_count', sa.Integer(), nullable=False,
                  server_default='0'),
        sa.Column('acknowledged_at', sa.DateTime(), nullable=True),
        sa.Column('acknowledged_by_user_id', sa.String(), nullable=True),
        sa.ForeignKeyConstraint(['organization_id'], ['organizations.id'],
                                name='fk_supplier_bank_changes_organization'),
        sa.ForeignKeyConstraint(['supplier_id'], ['suppliers.id'],
                                name='fk_supplier_bank_changes_supplier'),
        sa.ForeignKeyConstraint(['changed_by_user_id'], ['users.id'],
                                name='fk_supplier_bank_changes_changed_by'),
        sa.ForeignKeyConstraint(['acknowledged_by_user_id'], ['users.id'],
                                name='fk_supplier_bank_changes_acknowledged_by'),
        sa.PrimaryKeyConstraint('id', name='pk_supplier_bank_changes'),
    )
    with op.batch_alter_table('supplier_bank_changes', schema=None) as batch_op:
        batch_op.create_index(
            batch_op.f('ix_supplier_bank_changes_organization_id'),
            ['organization_id'], unique=False,
        )
        batch_op.create_index(
            batch_op.f('ix_supplier_bank_changes_supplier_id'),
            ['supplier_id'], unique=False,
        )
        batch_op.create_index(
            batch_op.f('ix_supplier_bank_changes_changed_at'),
            ['changed_at'], unique=False,
        )
        # The dashboard's question is "what has nobody acknowledged", so that
        # is the column the index is for.
        batch_op.create_index(
            batch_op.f('ix_supplier_bank_changes_acknowledged_at'),
            ['acknowledged_at'], unique=False,
        )


def downgrade():
    with op.batch_alter_table('supplier_bank_changes', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_supplier_bank_changes_acknowledged_at'))
        batch_op.drop_index(batch_op.f('ix_supplier_bank_changes_changed_at'))
        batch_op.drop_index(batch_op.f('ix_supplier_bank_changes_supplier_id'))
        batch_op.drop_index(batch_op.f('ix_supplier_bank_changes_organization_id'))
    op.drop_table('supplier_bank_changes')

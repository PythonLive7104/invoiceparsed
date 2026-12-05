"""per-organization validation settings (P1.2)

One table, two nullable columns in it, nothing to backfill.

Both columns are nullable **on purpose, and NULL is not the same as empty**:

* `required_fields` NULL means "use the product defaults"; an empty string
  means "require nothing". An organization that deliberately requires nothing
  has made a choice, and collapsing that into NULL would have the next read
  silently restore the defaults and start flagging every invoice again.
* `low_confidence_threshold` NULL means "use the default", so the default can
  change in a release without rewriting every row that never customized it.

A row per organization is created lazily on first read, so this migration
creates no data.
"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = 'e8b247f1d903'
down_revision = 'd5a91c3b7e68'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        'validation_settings',
        sa.Column('id', sa.String(), nullable=False),
        sa.Column('organization_id', sa.String(), nullable=False),
        sa.Column('required_fields', sa.String(length=300), nullable=True),
        sa.Column('low_confidence_threshold', sa.Numeric(4, 3), nullable=True),
        sa.Column('updated_at', sa.DateTime(), nullable=True),
        sa.Column('updated_by_user_id', sa.String(), nullable=True),
        sa.ForeignKeyConstraint(['organization_id'], ['organizations.id'],
                                name='fk_validation_settings_organization'),
        sa.ForeignKeyConstraint(['updated_by_user_id'], ['users.id'],
                                name='fk_validation_settings_updated_by'),
        sa.PrimaryKeyConstraint('id', name='pk_validation_settings'),
    )
    with op.batch_alter_table('validation_settings', schema=None) as batch_op:
        batch_op.create_index(
            batch_op.f('ix_validation_settings_organization_id'),
            ['organization_id'], unique=True,
        )


def downgrade():
    with op.batch_alter_table('validation_settings', schema=None) as batch_op:
        batch_op.drop_index(
            batch_op.f('ix_validation_settings_organization_id')
        )
    op.drop_table('validation_settings')

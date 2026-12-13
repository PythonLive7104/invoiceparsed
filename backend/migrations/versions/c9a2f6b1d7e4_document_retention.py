"""document retention: organizations.document_retention_days, extractions.files_purged_at

Two nullable columns, nothing to backfill. NULL retention means "keep forever
unless the platform default says otherwise", so no existing organization's
behaviour changes on deploy.
"""
import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision = 'c9a2f6b1d7e4'
down_revision = 'b7e3d905a1c2'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('organizations', schema=None) as batch_op:
        batch_op.add_column(sa.Column('document_retention_days', sa.Integer(), nullable=True))
    with op.batch_alter_table('extractions', schema=None) as batch_op:
        batch_op.add_column(sa.Column('files_purged_at', sa.DateTime(), nullable=True))
        batch_op.create_index(
            batch_op.f('ix_extractions_files_purged_at'), ['files_purged_at'], unique=False
        )


def downgrade():
    with op.batch_alter_table('extractions', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_extractions_files_purged_at'))
        batch_op.drop_column('files_purged_at')
    with op.batch_alter_table('organizations', schema=None) as batch_op:
        batch_op.drop_column('document_retention_days')

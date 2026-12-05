"""financial assistant audit trail (P4.5)

One table, nothing to backfill.

It records who asked what and which operation ran with which VALIDATED
parameters - and deliberately not the result. Results are re-derivable from the
records, may be sensitive, and a log that duplicated them would be a second,
ungoverned copy of the figures.

`user_id` is nullable so the row survives the user it describes. An audit trail
that loses rows when somebody leaves is not an audit trail.

Named constraints throughout, so the downgrade works in SQLite batch mode as
well as on Postgres.
"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = 'f2c6d8a41b05'
down_revision = 'e8b247f1d903'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        'assistant_queries',
        sa.Column('id', sa.String(), nullable=False),
        sa.Column('organization_id', sa.String(), nullable=False),
        sa.Column('user_id', sa.String(), nullable=True),
        sa.Column('source', sa.String(length=10), nullable=False),
        sa.Column('question', sa.String(length=500), nullable=True),
        sa.Column('operation', sa.String(length=60), nullable=True),
        sa.Column('params', sa.Text(), nullable=True),
        sa.Column('outcome', sa.String(length=20), nullable=False),
        sa.Column('narrated', sa.Boolean(), nullable=False,
                  server_default=sa.text('0')),
        sa.Column('narrative_rejected', sa.String(length=40), nullable=True),
        sa.Column('row_count', sa.Integer(), nullable=False,
                  server_default='0'),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(['organization_id'], ['organizations.id'],
                                name='fk_assistant_queries_organization'),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'],
                                name='fk_assistant_queries_user'),
        sa.PrimaryKeyConstraint('id', name='pk_assistant_queries'),
    )
    with op.batch_alter_table('assistant_queries', schema=None) as batch_op:
        batch_op.create_index(
            batch_op.f('ix_assistant_queries_organization_id'),
            ['organization_id'], unique=False,
        )
        batch_op.create_index(
            batch_op.f('ix_assistant_queries_user_id'), ['user_id'], unique=False,
        )
        batch_op.create_index(
            batch_op.f('ix_assistant_queries_source'), ['source'], unique=False,
        )
        batch_op.create_index(
            batch_op.f('ix_assistant_queries_operation'), ['operation'],
            unique=False,
        )
        batch_op.create_index(
            batch_op.f('ix_assistant_queries_outcome'), ['outcome'], unique=False,
        )
        batch_op.create_index(
            batch_op.f('ix_assistant_queries_created_at'), ['created_at'],
            unique=False,
        )


def downgrade():
    with op.batch_alter_table('assistant_queries', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_assistant_queries_created_at'))
        batch_op.drop_index(batch_op.f('ix_assistant_queries_outcome'))
        batch_op.drop_index(batch_op.f('ix_assistant_queries_operation'))
        batch_op.drop_index(batch_op.f('ix_assistant_queries_source'))
        batch_op.drop_index(batch_op.f('ix_assistant_queries_user_id'))
        batch_op.drop_index(batch_op.f('ix_assistant_queries_organization_id'))
    op.drop_table('assistant_queries')

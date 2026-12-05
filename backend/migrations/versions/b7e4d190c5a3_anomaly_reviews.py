"""anomaly reviews (P4.4)

One table, holding the only thing anomaly detection stores: somebody looked at
a finding and said why it is acceptable. The findings themselves are
recomputed on every read and deliberately have no table — a stored anomaly
would go on asserting something that had stopped being true.

`subject_id` is deliberately **not** a foreign key. A finding's subject is an
extraction today and may be a supplier or a bank-detail change tomorrow, and a
constraint per possible subject type would make adding a rule a migration. The
cost is an orphaned review row if the subject is hard-deleted; the product
soft-deletes, and a review of something that no longer exists is invisible
rather than wrong.

Named constraints throughout, so the downgrade works in SQLite batch mode as
well as on Postgres.
"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = 'b7e4d190c5a3'
down_revision = 'a1c5e83f02b7'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        'anomaly_reviews',
        sa.Column('id', sa.String(), nullable=False),
        sa.Column('organization_id', sa.String(), nullable=False),
        sa.Column('code', sa.String(length=60), nullable=False),
        sa.Column('subject_id', sa.String(), nullable=False),
        sa.Column('note', sa.String(length=500), nullable=False),
        sa.Column('reviewed_by_user_id', sa.String(), nullable=True),
        sa.Column('reviewed_at', sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(['organization_id'], ['organizations.id'],
                                name='fk_anomaly_reviews_organization'),
        sa.ForeignKeyConstraint(['reviewed_by_user_id'], ['users.id'],
                                name='fk_anomaly_reviews_reviewed_by'),
        sa.PrimaryKeyConstraint('id', name='pk_anomaly_reviews'),
        sa.UniqueConstraint('organization_id', 'code', 'subject_id',
                            name='uq_anomaly_review_subject'),
    )
    with op.batch_alter_table('anomaly_reviews', schema=None) as batch_op:
        batch_op.create_index(
            batch_op.f('ix_anomaly_reviews_organization_id'),
            ['organization_id'], unique=False,
        )
        batch_op.create_index(
            batch_op.f('ix_anomaly_reviews_subject_id'),
            ['subject_id'], unique=False,
        )
        batch_op.create_index(
            batch_op.f('ix_anomaly_reviews_reviewed_at'),
            ['reviewed_at'], unique=False,
        )


def downgrade():
    with op.batch_alter_table('anomaly_reviews', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_anomaly_reviews_reviewed_at'))
        batch_op.drop_index(batch_op.f('ix_anomaly_reviews_subject_id'))
        batch_op.drop_index(batch_op.f('ix_anomaly_reviews_organization_id'))
    op.drop_table('anomaly_reviews')

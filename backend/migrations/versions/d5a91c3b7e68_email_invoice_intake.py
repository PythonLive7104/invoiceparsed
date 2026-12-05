"""email invoice intake (P2.8)

Three new tables, no columns on existing ones, so nothing to backfill.

`email_intake_settings.token` is UNIQUE across the installation, not per
organization: it is how an inbound message is routed to an organization at
all, and two organizations sharing a token would deliver one's invoices into
the other's books. The constraint is the mechanism, not a tidiness measure.

`inbound_emails.provider_message_id` is unique for the same kind of reason:
webhook delivery is at-least-once, and this constraint is what makes a
provider's retry harmless rather than a duplicate set of invoices and a
duplicate payment waiting to happen.

Named constraints throughout, so the downgrade works in SQLite batch mode as
well as on Postgres.
"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = 'd5a91c3b7e68'
down_revision = 'c3f8a7b25e14'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        'email_intake_settings',
        sa.Column('id', sa.String(), nullable=False),
        sa.Column('organization_id', sa.String(), nullable=False),
        sa.Column('token', sa.String(length=40), nullable=False),
        sa.Column('enabled', sa.Boolean(), nullable=False,
                  server_default=sa.text('0')),
        sa.Column('trust_known_suppliers', sa.Boolean(), nullable=False,
                  server_default=sa.text('1')),
        sa.Column('unknown_sender_action', sa.String(length=20), nullable=False,
                  server_default='quarantine'),
        sa.Column('created_at', sa.DateTime(), nullable=True),
        sa.Column('updated_at', sa.DateTime(), nullable=True),
        sa.Column('updated_by_user_id', sa.String(), nullable=True),
        sa.ForeignKeyConstraint(['organization_id'], ['organizations.id'],
                                name='fk_email_intake_organization'),
        sa.ForeignKeyConstraint(['updated_by_user_id'], ['users.id'],
                                name='fk_email_intake_updated_by'),
        sa.PrimaryKeyConstraint('id', name='pk_email_intake_settings'),
    )
    with op.batch_alter_table('email_intake_settings', schema=None) as batch_op:
        batch_op.create_index(
            batch_op.f('ix_email_intake_settings_organization_id'),
            ['organization_id'], unique=True,
        )
        batch_op.create_index(
            batch_op.f('ix_email_intake_settings_token'),
            ['token'], unique=True,
        )

    op.create_table(
        'email_senders',
        sa.Column('id', sa.String(), nullable=False),
        sa.Column('organization_id', sa.String(), nullable=False),
        sa.Column('pattern', sa.String(length=254), nullable=False),
        sa.Column('kind', sa.String(length=10), nullable=False,
                  server_default='allowed'),
        sa.Column('note', sa.String(length=300), nullable=True),
        sa.Column('created_at', sa.DateTime(), nullable=True),
        sa.Column('created_by_user_id', sa.String(), nullable=True),
        sa.ForeignKeyConstraint(['organization_id'], ['organizations.id'],
                                name='fk_email_senders_organization'),
        sa.ForeignKeyConstraint(['created_by_user_id'], ['users.id'],
                                name='fk_email_senders_created_by'),
        sa.PrimaryKeyConstraint('id', name='pk_email_senders'),
        sa.UniqueConstraint('organization_id', 'pattern',
                            name='uq_email_sender_pattern'),
    )
    with op.batch_alter_table('email_senders', schema=None) as batch_op:
        batch_op.create_index(
            batch_op.f('ix_email_senders_organization_id'),
            ['organization_id'], unique=False,
        )

    op.create_table(
        'inbound_emails',
        sa.Column('id', sa.String(), nullable=False),
        sa.Column('organization_id', sa.String(), nullable=True),
        sa.Column('provider_message_id', sa.String(length=200), nullable=False),
        sa.Column('from_address', sa.String(length=254), nullable=True),
        sa.Column('to_address', sa.String(length=254), nullable=True),
        sa.Column('subject', sa.String(length=500), nullable=True),
        sa.Column('received_at', sa.DateTime(), nullable=False),
        sa.Column('status', sa.String(length=20), nullable=False),
        sa.Column('reason', sa.String(length=300), nullable=True),
        sa.Column('attachment_count', sa.Integer(), nullable=False,
                  server_default='0'),
        sa.Column('accepted_count', sa.Integer(), nullable=False,
                  server_default='0'),
        sa.Column('attachment_names', sa.Text(), nullable=True),
        sa.Column('extraction_ids', sa.Text(), nullable=True),
        sa.Column('released_at', sa.DateTime(), nullable=True),
        sa.Column('released_by_user_id', sa.String(), nullable=True),
        sa.ForeignKeyConstraint(['organization_id'], ['organizations.id'],
                                name='fk_inbound_emails_organization'),
        sa.ForeignKeyConstraint(['released_by_user_id'], ['users.id'],
                                name='fk_inbound_emails_released_by'),
        sa.PrimaryKeyConstraint('id', name='pk_inbound_emails'),
    )
    with op.batch_alter_table('inbound_emails', schema=None) as batch_op:
        batch_op.create_index(
            batch_op.f('ix_inbound_emails_organization_id'),
            ['organization_id'], unique=False,
        )
        batch_op.create_index(
            batch_op.f('ix_inbound_emails_provider_message_id'),
            ['provider_message_id'], unique=True,
        )
        batch_op.create_index(
            batch_op.f('ix_inbound_emails_from_address'),
            ['from_address'], unique=False,
        )
        batch_op.create_index(
            batch_op.f('ix_inbound_emails_received_at'),
            ['received_at'], unique=False,
        )
        batch_op.create_index(
            batch_op.f('ix_inbound_emails_status'), ['status'], unique=False,
        )


def downgrade():
    with op.batch_alter_table('inbound_emails', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_inbound_emails_status'))
        batch_op.drop_index(batch_op.f('ix_inbound_emails_received_at'))
        batch_op.drop_index(batch_op.f('ix_inbound_emails_from_address'))
        batch_op.drop_index(batch_op.f('ix_inbound_emails_provider_message_id'))
        batch_op.drop_index(batch_op.f('ix_inbound_emails_organization_id'))
    op.drop_table('inbound_emails')

    with op.batch_alter_table('email_senders', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_email_senders_organization_id'))
    op.drop_table('email_senders')

    with op.batch_alter_table('email_intake_settings', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_email_intake_settings_token'))
        batch_op.drop_index(batch_op.f('ix_email_intake_settings_organization_id'))
    op.drop_table('email_intake_settings')

"""users.token_version — lets a password change revoke existing sessions

A JWT is self-contained, so nothing server-side could invalidate one before its
30-day expiry. The token now carries the user's `token_version` ("tv"), and a
request is refused when it no longer matches the column. Bumping the column
signs the account out everywhere.

`server_default` is required: NOT NULL with no default fails on PostgreSQL
against a table with rows (tests/test_migrations.py refuses that pattern). It is
also what keeps every existing session alive across the deploy: tokens issued
before this change carry no "tv" claim and are read as version 0, which is the
value every existing row gets.
"""
import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision = 'b7e3d905a1c2'
down_revision = 'a4d17c92e0b8'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('users', schema=None) as batch_op:
        batch_op.add_column(
            sa.Column('token_version', sa.Integer(), nullable=False, server_default='0')
        )


def downgrade():
    with op.batch_alter_table('users', schema=None) as batch_op:
        batch_op.drop_column('token_version')

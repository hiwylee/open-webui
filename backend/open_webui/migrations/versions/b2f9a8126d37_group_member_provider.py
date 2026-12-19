"""Track the provider that granted a membership. Leave pre-existing grants unattributed."""

import sqlalchemy as sa
from alembic import op

revision = 'b2f9a8126d37'
down_revision = '7d2f4b9c1e60'
branch_labels = None
depends_on = None


def upgrade():
    op.add_column('group_member', sa.Column('oauth_provider', sa.String(255), nullable=True))


def downgrade():
    op.drop_column('group_member', 'oauth_provider')

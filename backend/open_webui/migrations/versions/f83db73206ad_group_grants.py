"""Retain independent OAuth and manual grants for one effective membership."""

import sqlalchemy as sa
from alembic import op

revision = 'f83db73206ad'
down_revision = 'b2f9a8126d37'
branch_labels = None
depends_on = None


def upgrade():
    op.add_column('group_member', sa.Column('extra_oauth_providers', sa.JSON(), nullable=True))


def downgrade():
    raise RuntimeError('Downgrade would discard grant sources. Restore a verified backup.')

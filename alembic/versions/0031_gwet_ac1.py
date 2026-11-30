"""gwet ac1: a third agreement metric, besides Fleiss' kappa and the Jaccard index (IoU)

Agreements worked out before have no AC1 (null) until their hotspot is judged again.

Revision ID: 0031_gwet_ac1
Revises: 0030_refresh_token_hashes
Create Date: 2026-11-30 12:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = '0031_gwet_ac1'
down_revision: Union[str, Sequence[str], None] = '0030_refresh_token_hashes'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# The CHECK of the `agreement_metric` enum on each table, and the column it guards.
METRIC_COLUMNS = (('organizations', 'agreement_metric'), ('hotspot_agreements', 'metric'))


def _allow(metrics: str) -> None:
    for table, column in METRIC_COLUMNS:
        name = op.f(f'ck_{table}_agreement_metric')
        with op.batch_alter_table(table) as batch_op:
            batch_op.drop_constraint(name, type_='check')
            batch_op.create_check_constraint(name, f"{column} IN ({metrics})")


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column('hotspot_agreements', sa.Column('ac1', sa.Float(), nullable=True))
    _allow("'kappa', 'ac1', 'iou'")


def downgrade() -> None:
    """Downgrade schema. An organization judging by AC1 goes back to kappa."""
    op.execute("UPDATE organizations SET agreement_metric = 'kappa' WHERE agreement_metric = 'ac1'")
    op.execute("UPDATE hotspot_agreements SET metric = 'kappa' WHERE metric = 'ac1'")
    _allow("'kappa', 'iou'")
    op.drop_column('hotspot_agreements', 'ac1')

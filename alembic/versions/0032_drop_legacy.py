"""drop legacy: categories and annotator groups, the confidence rescore, and hotspots annotated before layers

None of them is used any more: no category or group is assigned, no rescore is waiting, and every hotspot is
reannotated in layers. The agreements worked out before Gwet's AC1 existed get it now, so all three figures are
required.

Revision ID: 0032_drop_legacy
Revises: 0031_gwet_ac1
Create Date: 2026-12-11 12:00:00.000000

"""
from collections import defaultdict
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

# revision identifiers, used by Alembic.
revision: str = '0032_drop_legacy'
down_revision: Union[str, Sequence[str], None] = '0031_gwet_ac1'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _fill_ac1() -> None:
    """Works out AC1 for the agreements that lack it, from the same cells as the other figures (see
    `HotspotReannotationService._judge`); the other figures, and the verdicts, stay as they are."""
    # The app's own computation, so the figures match those of new agreements.
    from app.services.agreement import Cell, compute, polygon_of

    connection = op.get_bind()
    hotspot_ids = connection.scalars(sa.text("SELECT hotspot_id FROM hotspot_agreements WHERE ac1 IS NULL")).all()
    for hotspot_id in hotspot_ids:
        confirmed = connection.scalars(
            sa.text("SELECT account_id FROM hotspot_reannotations WHERE hotspot_id = :id AND status = 'confirmed'"),
            {"id": hotspot_id},
        ).all()
        rows = connection.execute(
            sa.text(
                "SELECT id, cell_type_id, geometry, origin_id, source, created_by_id FROM hotspot_annotations"
                " WHERE hotspot_id = :id AND kind = 'cell'"
            ),
            {"id": hotspot_id},
        ).all()
        model: list[Cell] = []
        layers: dict[int, list[Cell]] = defaultdict(list, {account_id: [] for account_id in confirmed})
        for annotation_id, cell_type_id, geometry, origin_id, source, created_by_id in rows:
            cell = Cell(annotation_id, cell_type_id or 0, polygon_of(geometry), origin_id)
            if source == 'model':
                model.append(cell)
            if created_by_id in confirmed:
                layers[created_by_id].append(cell)
        result = compute(model, layers)
        per_annotator = connection.scalar(
            sa.text("SELECT per_annotator FROM hotspot_agreements WHERE hotspot_id = :id"), {"id": hotspot_id}
        )
        for account_id, figures in result.annotators.items():
            if str(account_id) in per_annotator:
                per_annotator[str(account_id)]["ac1_without"] = figures.ac1_without
        connection.execute(
            sa.text(
                "UPDATE hotspot_agreements SET ac1 = :ac1, per_annotator = :per_annotator WHERE hotspot_id = :id"
            ).bindparams(sa.bindparam("per_annotator", type_=JSONB)),
            {"ac1": result.ac1, "per_annotator": per_annotator, "id": hotspot_id},
        )


def upgrade() -> None:
    """Upgrade schema."""
    op.drop_table('annotator_category')
    op.drop_constraint(
        op.f('fk_annotator_profiles_group_id_annotation_groups'), 'annotator_profiles', type_='foreignkey'
    )
    op.drop_column('annotator_profiles', 'group_id')
    op.drop_table('categories')
    op.drop_table('annotation_groups')

    op.drop_column('hotspots', 'confidence_error')
    op.drop_column('hotspots', 'confidence_requested_at')
    op.drop_column('hotspots', 'confidence_pending')

    op.execute("DELETE FROM hotspots WHERE NOT layered")
    op.drop_column('hotspots', 'layered')

    _fill_ac1()
    for column in ('kappa', 'ac1', 'iou'):
        op.alter_column('hotspot_agreements', column, existing_type=sa.Float(), nullable=False)


def downgrade() -> None:
    """Downgrade schema. The dropped rows (none when this was written) are not brought back."""
    for column in ('kappa', 'ac1', 'iou'):
        op.alter_column('hotspot_agreements', column, existing_type=sa.Float(), nullable=True)

    op.add_column('hotspots', sa.Column('layered', sa.Boolean(), server_default=sa.true(), nullable=False))

    op.add_column(
        'hotspots', sa.Column('confidence_pending', sa.Boolean(), server_default=sa.false(), nullable=False)
    )
    op.add_column('hotspots', sa.Column('confidence_requested_at', sa.DateTime(timezone=True), nullable=True))
    op.add_column('hotspots', sa.Column('confidence_error', sa.Text(), nullable=True))

    op.create_table('annotation_groups',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('name', sa.String(), nullable=False),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_annotation_groups')),
    sa.UniqueConstraint('name', name=op.f('uq_annotation_groups_name'))
    )
    op.create_table('categories',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('name', sa.String(), nullable=False),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_categories')),
    sa.UniqueConstraint('name', name=op.f('uq_categories_name'))
    )
    op.add_column('annotator_profiles', sa.Column('group_id', sa.Integer(), nullable=True))
    op.create_foreign_key(
        op.f('fk_annotator_profiles_group_id_annotation_groups'), 'annotator_profiles', 'annotation_groups',
        ['group_id'], ['id'], ondelete='SET NULL'
    )
    op.create_table('annotator_category',
    sa.Column('annotator_id', sa.Integer(), nullable=False),
    sa.Column('category_id', sa.Integer(), nullable=False),
    sa.ForeignKeyConstraint(['annotator_id'], ['annotator_profiles.id'], name=op.f('fk_annotator_category_annotator_id_annotator_profiles'), ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['category_id'], ['categories.id'], name=op.f('fk_annotator_category_category_id_categories'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('annotator_id', 'category_id', name=op.f('pk_annotator_category'))
    )

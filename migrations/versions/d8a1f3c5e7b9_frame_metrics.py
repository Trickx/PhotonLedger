"""star measurements per light, parser version of WBPP logs

Revision ID: d8a1f3c5e7b9
Revises: c6f9a2d8e4b3
Create Date: 2026-11-28 18:00:00

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = 'd8a1f3c5e7b9'
down_revision = 'c6f9a2d8e4b3'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        'frame_metric',
        sa.Column('frame_id', sa.Integer(), nullable=False),
        sa.Column('version', sa.Integer(), nullable=False),
        sa.Column('mtime', sa.Float(), nullable=False),
        sa.Column('stars', sa.Integer(), nullable=True),
        sa.Column('hfr_px', sa.Float(), nullable=True),
        sa.Column('fwhm_px', sa.Float(), nullable=True),
        sa.Column('scale', sa.Float(), nullable=True),
        sa.Column('ecc', sa.Float(), nullable=True),
        sa.Column('background', sa.Float(), nullable=True),
        sa.Column('noise', sa.Float(), nullable=True),
        sa.Column('seconds', sa.Float(), nullable=True),
        sa.Column('error', sa.Text(), nullable=True),
        sa.ForeignKeyConstraint(['frame_id'], ['frame.id'], name=op.f('fk_frame_metric_frame_id_frame'),
                                ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('frame_id', name=op.f('pk_frame_metric')),
    )
    with op.batch_alter_table('wbpp_run', schema=None) as batch_op:
        batch_op.add_column(sa.Column('parser', sa.Integer(), server_default='0', nullable=False))


def downgrade():
    with op.batch_alter_table('wbpp_run', schema=None) as batch_op:
        batch_op.drop_column('parser')
    op.drop_table('frame_metric')

"""kyc submissions

Revision ID: 0004
Revises: 0003
Create Date: 2026-12-17 09:00:00

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = '0004'
down_revision: Union[str, Sequence[str], None] = '0002'  # LOCAL TEST VALUE: lead must set '0003' at merge
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table('kyc_submissions',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('user_id', sa.Integer(), nullable=False),
    sa.Column('doc_type', sa.String(length=20), nullable=False),
    sa.Column('front_upload_id', sa.Integer(), nullable=False),
    sa.Column('back_upload_id', sa.Integer(), nullable=True),
    sa.Column('selfie_upload_id', sa.Integer(), nullable=False),
    sa.Column('status', sa.String(length=10), nullable=False),
    sa.Column('reason', sa.String(length=200), nullable=True),
    sa.Column('reviewer_id', sa.Integer(), nullable=True),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.Column('decided_at', sa.DateTime(), nullable=True),
    sa.ForeignKeyConstraint(['back_upload_id'], ['uploads.id'], ),
    sa.ForeignKeyConstraint(['front_upload_id'], ['uploads.id'], ),
    sa.ForeignKeyConstraint(['reviewer_id'], ['users.id'], ),
    sa.ForeignKeyConstraint(['selfie_upload_id'], ['uploads.id'], ),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('kyc_submissions', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_kyc_submissions_status'), ['status'], unique=False)
        batch_op.create_index(batch_op.f('ix_kyc_submissions_user_id'), ['user_id'], unique=False)


def downgrade() -> None:
    with op.batch_alter_table('kyc_submissions', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_kyc_submissions_user_id'))
        batch_op.drop_index(batch_op.f('ix_kyc_submissions_status'))
    op.drop_table('kyc_submissions')

"""fx rates and app settings

Revision ID: 0007
Revises: 0006
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = '0007'
down_revision: Union[str, Sequence[str], None] = '0006'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table('fx_rates',
                    sa.Column('id', sa.Integer(), nullable=False),
                    sa.Column('ccy', sa.String(length=3), nullable=False),
                    sa.Column('rate_ppm', sa.BigInteger(), nullable=False),
                    sa.Column('source', sa.String(length=12), nullable=False),
                    sa.Column('provider_ts', sa.DateTime(), nullable=True),
                    sa.Column('fetched_at', sa.DateTime(), nullable=False),
                    sa.PrimaryKeyConstraint('id'))
    op.create_index('ix_fx_rates_ccy', 'fx_rates', ['ccy'])
    op.create_index('ix_fx_rates_fetched_at', 'fx_rates', ['fetched_at'])
    op.create_table('app_settings',
                    sa.Column('key', sa.String(length=40), nullable=False),
                    sa.Column('value', sa.Text(), nullable=False),
                    sa.Column('updated_by', sa.Integer(), nullable=True),
                    sa.Column('updated_at', sa.DateTime(), nullable=False),
                    sa.ForeignKeyConstraint(['updated_by'], ['users.id']),
                    sa.PrimaryKeyConstraint('key'))


def downgrade() -> None:
    op.drop_table('app_settings')
    op.drop_index('ix_fx_rates_fetched_at', table_name='fx_rates')
    op.drop_index('ix_fx_rates_ccy', table_name='fx_rates')
    op.drop_table('fx_rates')

# Copyright (c) 2020-2026 CRS4
#
# Permission is hereby granted, free of charge, to any person obtaining a copy
# of this software and associated documentation files (the "Software"), to deal
# in the Software without restriction, including without limitation the rights
# to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
# copies of the Software, and to permit persons to whom the Software is
# furnished to do so, subject to the following conditions:
#
# The above copyright notice and this permission notice shall be included in all
# copies or substantial portions of the Software.
#
# THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
# IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
# FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
# AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
# LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
# OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
# SOFTWARE.

"""Adapt OAuth2 token tables to the Authlib 1.x OAuth2TokenMixin schema

Authlib 1.x replaced the boolean ``revoked`` column of ``OAuth2TokenMixin`` with the
``access_token_revoked_at`` / ``refresh_token_revoked_at`` (Unix-time integer) columns.
This affects the two tables that mix in ``OAuth2TokenMixin``:
``oauth2_client_token`` (server ``Token``) and ``external_service_access_token``
(``ExternalServiceAccessToken``).

The migration is defensive about column/table existence: on a database created from
scratch with the Authlib-1.x models (``db.create_all()``) it is effectively a no-op.

Revision ID: 927109a865f2
Revises: 3c9d2a4e1b73
Create Date: 2026-05-12 21:30:00.000000

"""

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = '927109a865f2'
down_revision = '3c9d2a4e1b73'
branch_labels = None
depends_on = None

_TABLES = ('oauth2_client_token', 'external_service_access_token')


def _inspector():
    return sa.inspect(op.get_bind())


def _has_table(insp, table):
    return table in insp.get_table_names()


def _has_column(insp, table, column):
    return any(c['name'] == column for c in insp.get_columns(table))


def upgrade():
    insp = _inspector()
    for table in _TABLES:
        if not _has_table(insp, table):
            continue
        if _has_column(insp, table, 'revoked'):
            op.drop_column(table, 'revoked')
        for col in ('access_token_revoked_at', 'refresh_token_revoked_at'):
            if not _has_column(insp, table, col):
                op.add_column(table, sa.Column(col, sa.Integer(), nullable=False, server_default='0'))
                op.alter_column(table, col, server_default=None)


def downgrade():
    insp = _inspector()
    for table in _TABLES:
        if not _has_table(insp, table):
            continue
        for col in ('refresh_token_revoked_at', 'access_token_revoked_at'):
            if _has_column(insp, table, col):
                op.drop_column(table, col)
        if not _has_column(insp, table, 'revoked'):
            op.add_column(table, sa.Column('revoked', sa.Boolean(), nullable=False, server_default=sa.false()))
            op.alter_column(table, 'revoked', server_default=None)

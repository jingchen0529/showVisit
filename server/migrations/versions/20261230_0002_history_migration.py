"""历史数据迁移管理，仅新增独立表。"""

from alembic import op

from server.models import MigrationBatch, MigrationChange, MigrationJob

revision = "20261230_0002"
down_revision = "20261225_0001"
branch_labels = None
depends_on = None

_TABLES = (MigrationJob.__table__, MigrationBatch.__table__, MigrationChange.__table__)


def upgrade() -> None:
    for table in _TABLES:
        table.create(op.get_bind(), checkfirst=True)


def downgrade() -> None:
    for table in reversed(_TABLES):
        table.drop(op.get_bind(), checkfirst=True)

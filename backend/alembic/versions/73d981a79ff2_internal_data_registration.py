"""내부 데이터 등록 출처와 업로드 처리 건수"""

import sqlalchemy as sa
from alembic import op

revision = "73d981a79ff2"
down_revision = "9a0e03dfc4e4"
branch_labels = None
depends_on = None

DATA_TABLES = ("financial_monthly", "product_monthly", "customer_monthly", "material_purchases")
COUNT_FIELDS = ("inserted_count", "updated_count", "unchanged_count", "error_count")


def upgrade() -> None:
    for table in DATA_TABLES:
        op.add_column(table, sa.Column("registered_at", sa.DateTime(), nullable=True))
        op.add_column(table, sa.Column("registration_method", sa.String(20), nullable=True))
    for field in COUNT_FIELDS:
        op.add_column("upload_records", sa.Column(field, sa.Integer(), nullable=True))


def downgrade() -> None:
    for table in DATA_TABLES:
        with op.batch_alter_table(table) as batch:
            batch.drop_column("registration_method")
            batch.drop_column("registered_at")
    with op.batch_alter_table("upload_records") as batch:
        for field in COUNT_FIELDS:
            batch.drop_column(field)

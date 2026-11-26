"""거래처 매출 대사 기준과 내부 데이터 변경 이력"""

import sqlalchemy as sa
from alembic import op

revision = "c38fe0b91da4"
down_revision = "73d981a79ff2"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("financial_monthly", sa.Column(
        "customer_revenue_complete", sa.Boolean(), nullable=False, server_default=sa.text("0")))
    op.create_table(
        "internal_data_changes",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("company_id", sa.Integer(), sa.ForeignKey("companies.id"), nullable=False),
        sa.Column("month", sa.String(7), nullable=False),
        sa.Column("data_kind", sa.String(50), nullable=False),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("action", sa.String(20), nullable=False),
        sa.Column("method", sa.String(20), nullable=False),
        sa.Column("fields", sa.JSON(), nullable=False),
        sa.Column("changed_by", sa.String(100), nullable=False),
        sa.Column("upload_id", sa.Integer(), sa.ForeignKey("upload_records.id"), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
    )
    op.create_index("ix_internal_data_changes_company_month_id", "internal_data_changes", ["company_id", "month", "id"])


def downgrade() -> None:
    op.drop_table("internal_data_changes")
    with op.batch_alter_table("financial_monthly") as batch:
        batch.drop_column("customer_revenue_complete")

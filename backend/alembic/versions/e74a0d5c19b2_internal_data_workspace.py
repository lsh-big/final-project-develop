"""외화 결제예정, 차입금 기준일 잔액 및 월별 마감"""

import sqlalchemy as sa
from alembic import op

revision = "e74a0d5c19b2"
down_revision = "c38fe0b91da4"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "fx_settlements",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("company_id", sa.Integer(), sa.ForeignKey("companies.id"), nullable=False),
        sa.Column("counterparty", sa.String(200), nullable=False),
        sa.Column("direction", sa.String(10), nullable=False),
        sa.Column("currency", sa.String(3), nullable=False),
        sa.Column("amount_minor", sa.BigInteger(), nullable=False),
        sa.Column("due_on", sa.Date(), nullable=False),
        sa.Column("status", sa.String(10), nullable=False),
    )
    op.create_index("ix_fx_settlements_company_due", "fx_settlements", ["company_id", "due_on"])
    op.create_table(
        "loan_balances",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("company_id", sa.Integer(), sa.ForeignKey("companies.id"), nullable=False),
        sa.Column("loan_ref", sa.String(60), nullable=False),
        sa.Column("lender", sa.String(200), nullable=False),
        sa.Column("currency", sa.String(3), nullable=False),
        sa.Column("balance_minor", sa.BigInteger(), nullable=False),
        sa.Column("rate_units", sa.Integer(), nullable=False),
        sa.Column("rate_type", sa.String(10), nullable=False),
        sa.Column("as_of", sa.Date(), nullable=False),
        sa.Column("repricing_on", sa.Date(), nullable=True),
        sa.UniqueConstraint("company_id", "loan_ref", "as_of", name="uq_loan_balance_reference_date"),
    )
    op.create_table(
        "monthly_closes",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("company_id", sa.Integer(), sa.ForeignKey("companies.id"), nullable=False),
        sa.Column("month", sa.String(7), nullable=False),
        sa.Column("revision", sa.String(64), nullable=False),
        sa.Column("checklist", sa.JSON(), nullable=False),
        sa.Column("confirmed_by_id", sa.Integer(), nullable=False),
        sa.Column("confirmed_by", sa.String(100), nullable=False),
        sa.Column("confirmed_at", sa.DateTime(), nullable=False),
        sa.Column("note", sa.Text(), nullable=False),
    )
    op.create_index("ix_monthly_closes_company_month", "monthly_closes", ["company_id", "month", "id"])


def downgrade() -> None:
    op.drop_table("monthly_closes")
    op.drop_table("loan_balances")
    op.drop_table("fx_settlements")

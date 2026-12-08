"""외화 결제예정, 차입금 기준일 잔액 및 월별 마감."""

import hashlib
import json
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator, model_validator
from sqlalchemy import and_, func
from sqlalchemy.orm import Session

from ..database import get_db
from ..deps import audit, get_current_user, require_write
from ..models import AuditLog, FXSettlement, InternalDataChange, LoanBalance, MonthlyClose, User
from ..utils import month_range
from .financial import (
    KIND_LABEL, _customer_reconciliations, _lock_registrations, _monthly_registration_checks, _validate_month,
)

router = APIRouter(prefix="/api/financial/workspace", tags=["financial-workspace"])

Amount = Annotated[Decimal, Field(ge=0, max_digits=15, decimal_places=2)]
Name = Annotated[str, StringConstraints(min_length=1, max_length=200)]
Currency = Annotated[str, StringConstraints(pattern=r"^[A-Z]{3}$")]


class CurrencyInput(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    currency: Currency

    @field_validator("currency", mode="before")
    @classmethod
    def normalize_currency(cls, value):
        return value.strip().upper() if isinstance(value, str) else value


class SettlementInput(CurrencyInput):
    counterparty: Name
    direction: Literal["receive", "pay"]
    amount: Amount
    due_on: date
    status: Literal["pending", "completed"] = "pending"

    @model_validator(mode="after")
    def validate_settlement(self):
        if self.amount == 0 or self.currency == "KRW":
            raise ValueError("외화 결제예정에는 원화 이외의 통화와 0보다 큰 금액을 입력하세요.")
        return self


class LoanInput(CurrencyInput):
    loan_ref: Annotated[str, StringConstraints(min_length=1, max_length=60)]
    lender: Name
    balance: Amount
    rate: Decimal = Field(ge=0, le=100, decimal_places=4)
    rate_type: Literal["fixed", "variable"]
    as_of: date
    repricing_on: date | None = None

    @field_validator("loan_ref", mode="before")
    @classmethod
    def normalize_reference(cls, value):
        return value.strip().upper() if isinstance(value, str) else value

    @model_validator(mode="after")
    def validate_repricing(self):
        if self.repricing_on is not None and (self.rate_type == "fixed" or self.repricing_on < self.as_of):
            raise ValueError("변동금리의 다음 재산정일은 잔액 기준일과 같거나 이후여야 합니다.")
        return self


class CloseInput(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    revision: str = Field(pattern=r"^[a-f0-9]{64}$")
    note: str = Field(default="", max_length=500)


def _amount(value: int) -> str:
    return format(Decimal(value).scaleb(-2), "f")


def _owned_row(db: Session, model, user: User, record_id: int):
    row = db.query(model).filter_by(company_id=user.company_id, id=record_id).with_for_update().first()
    if row is None:
        raise HTTPException(404, "현재 기업에서 해당 데이터를 찾을 수 없습니다.")
    return row


def _settlement(row: FXSettlement) -> dict:
    return {"id": row.id, "counterparty": row.counterparty, "direction": row.direction,
            "currency": row.currency, "amount": _amount(row.amount_minor), "due_on": row.due_on,
            "status": row.status}


@router.get("/settlements")
def list_settlements(start: date, end: date, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    if end < start:
        raise HTTPException(400, "종료일은 시작일과 같거나 이후여야 합니다.")
    rows = db.query(FXSettlement).filter(
        FXSettlement.company_id == user.company_id, FXSettlement.due_on.between(start, end),
    ).order_by(FXSettlement.due_on, FXSettlement.id).all()
    totals = defaultdict(lambda: {"receive": 0, "pay": 0})
    for row in rows:
        if row.status == "pending":
            totals[row.currency][row.direction] += row.amount_minor
    return {"items": [_settlement(row) for row in rows], "totals": [
        {"currency": currency, "receive": _amount(total["receive"]), "pay": _amount(total["pay"]),
         "net": _amount(total["receive"] - total["pay"])}
        for currency, total in sorted(totals.items())
    ]}


def _save_settlement(db: Session, user: User, body: SettlementInput, record_id: int | None = None):
    _lock_registrations(db, user.company_id)
    values = body.model_dump(exclude={"amount"})
    values["amount_minor"] = int(body.amount * 100)
    if record_id is None:
        row = FXSettlement(company_id=user.company_id, **values)
        db.add(row)
        db.flush()
    else:
        row = _owned_row(db, FXSettlement, user, record_id)
        for key, value in values.items():
            setattr(row, key, value)
    audit(db, user, "FX_SETTLEMENT_SAVE", "fx_settlement", row.id, row.status)
    result = _settlement(row)
    db.commit()
    return result


@router.post("/settlements", status_code=201)
def create_settlement(body: SettlementInput, user: User = Depends(require_write), db: Session = Depends(get_db)):
    return _save_settlement(db, user, body)


@router.put("/settlements/{record_id}")
def update_settlement(record_id: int, body: SettlementInput, user: User = Depends(require_write),
                      db: Session = Depends(get_db)):
    return _save_settlement(db, user, body, record_id)


@router.patch("/settlements/{record_id}/complete")
def complete_settlement(record_id: int, user: User = Depends(require_write), db: Session = Depends(get_db)):
    _lock_registrations(db, user.company_id)
    row = _owned_row(db, FXSettlement, user, record_id)
    if row.status != "completed":
        row.status = "completed"
        audit(db, user, "FX_SETTLEMENT_COMPLETE", "fx_settlement", row.id)
    result = _settlement(row)
    db.commit()
    return result


def _delete_record(db: Session, user: User, model, record_id: int, action: str):
    _lock_registrations(db, user.company_id)
    row = _owned_row(db, model, user, record_id)
    audit(db, user, action, model.__tablename__, row.id)
    db.delete(row)
    db.commit()
    return {"ok": True}


@router.delete("/settlements/{record_id}")
def delete_settlement(record_id: int, user: User = Depends(require_write), db: Session = Depends(get_db)):
    return _delete_record(db, user, FXSettlement, record_id, "FX_SETTLEMENT_DELETE")


def _loan(row: LoanBalance) -> dict:
    return {"id": row.id, "loan_ref": row.loan_ref, "lender": row.lender, "currency": row.currency,
            "balance": _amount(row.balance_minor), "rate": format(Decimal(row.rate_units).scaleb(-4), "f"),
            "rate_type": row.rate_type, "as_of": row.as_of, "repricing_on": row.repricing_on}


@router.get("/loans")
def list_loans(as_of: date, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    latest = db.query(LoanBalance.loan_ref, func.max(LoanBalance.as_of).label("as_of")).filter(
        LoanBalance.company_id == user.company_id, LoanBalance.as_of <= as_of,
    ).group_by(LoanBalance.loan_ref).subquery()
    rows = db.query(LoanBalance).join(latest, and_(
        LoanBalance.loan_ref == latest.c.loan_ref, LoanBalance.as_of == latest.c.as_of,
    )).filter(LoanBalance.company_id == user.company_id).order_by(LoanBalance.loan_ref).all()
    totals = defaultdict(int)
    items = []
    for row in rows:
        totals[row.currency] += row.balance_minor
        days = (row.repricing_on - as_of).days if row.repricing_on and row.balance_minor else None
        items.append({**_loan(row), "repricing_days": days})
    return {"items": items, "totals": [
        {"currency": currency, "balance": _amount(balance)} for currency, balance in sorted(totals.items())
    ]}


def _save_loan(db: Session, user: User, body: LoanInput, record_id: int | None = None):
    _lock_registrations(db, user.company_id)
    row = _owned_row(db, LoanBalance, user, record_id) if record_id is not None else None
    duplicate = db.query(LoanBalance.id).filter_by(
        company_id=user.company_id, loan_ref=body.loan_ref, as_of=body.as_of,
    ).with_for_update().first()
    if duplicate is not None and duplicate.id != record_id:
        raise HTTPException(409, "같은 차입 식별자와 기준일의 잔액이 이미 등록되어 있습니다.")
    values = body.model_dump(exclude={"balance", "rate"})
    values.update(balance_minor=int(body.balance * 100), rate_units=int(body.rate * 10000))
    if row is None:
        row = LoanBalance(company_id=user.company_id, **values)
        db.add(row)
        db.flush()
    else:
        for key, value in values.items():
            setattr(row, key, value)
    audit(db, user, "LOAN_BALANCE_SAVE", "loan_balance", row.id, row.loan_ref)
    result = _loan(row)
    db.commit()
    return result


@router.post("/loans", status_code=201)
def create_loan(body: LoanInput, user: User = Depends(require_write), db: Session = Depends(get_db)):
    return _save_loan(db, user, body)


@router.put("/loans/{record_id}")
def update_loan(record_id: int, body: LoanInput, user: User = Depends(require_write),
                db: Session = Depends(get_db)):
    return _save_loan(db, user, body, record_id)


@router.delete("/loans/{record_id}")
def delete_loan(record_id: int, user: User = Depends(require_write), db: Session = Depends(get_db)):
    return _delete_record(db, user, LoanBalance, record_id, "LOAN_BALANCE_DELETE")


def _closing_states(db: Session, company_id: int | None, months: list[str]) -> list[dict]:
    registration = _monthly_registration_checks(db, company_id, months)
    reconciliations = _customer_reconciliations(db, company_id, months)
    versions = {
        (month, kind): change_id
        for month, kind, change_id in db.query(
            InternalDataChange.month, InternalDataChange.data_kind, func.max(InternalDataChange.id),
        ).filter(
            InternalDataChange.company_id == company_id, InternalDataChange.month.in_(months),
        ).group_by(InternalDataChange.month, InternalDataChange.data_kind)
    }
    coverage_versions = dict(db.query(AuditLog.target_id, func.max(AuditLog.id)).filter(
        AuditLog.company_id == company_id, AuditLog.action == "CUSTOMER_COVERAGE_UPDATE",
        AuditLog.target_id.in_(months),
    ).group_by(AuditLog.target_id).all())
    latest_ids = db.query(func.max(MonthlyClose.id)).filter(
        MonthlyClose.company_id == company_id, MonthlyClose.month.in_(months),
    ).group_by(MonthlyClose.month)
    confirmations = {
        row.month: row
        for row in db.query(MonthlyClose).filter(MonthlyClose.id.in_(latest_ids.statement))
    }
    states = []
    for month in months:
        checklist = {
            kind: {**item, "last_change": versions.get((month, kind))}
            for kind, item in registration[month].items()
        }
        checklist["reconciliation"] = {
            **reconciliations[month], "last_coverage_change": coverage_versions.get(month),
        }
        states.append(_closing_snapshot(month, checklist, confirmations.get(month)))
    return states


def _closing_snapshot(month: str, checklist: dict, latest: MonthlyClose | None) -> dict:
    revision = hashlib.sha256(json.dumps(checklist, sort_keys=True).encode()).hexdigest()
    changes = [key for key, value in checklist.items() if latest and latest.checklist.get(key) != value]
    issues = [key for key in KIND_LABEL if not checklist[key]["count"] or checklist[key]["needs_review"]]
    if checklist["reconciliation"]["status"] != "matched":
        issues.append("reconciliation")
    return {
        "month": month, "revision": revision, "checklist": checklist, "changed_items": changes, "issues": issues,
        "status": "open" if latest is None else "closed" if latest.revision == revision else "review",
        "can_confirm": checklist["financial_monthly"]["count"] == 1,
        "last_confirmation": {"by": latest.confirmed_by, "at": latest.confirmed_at.isoformat() + "Z",
                              "note": latest.note} if latest else None,
    }


def _closing_state(db: Session, user: User, month: str) -> dict:
    _validate_month(month)
    return _closing_states(db, user.company_id, [month])[0]


@router.get("/closing")
def list_monthly_closes(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    today = datetime.now(timezone(timedelta(hours=9))).date()
    months = list(reversed(month_range(12, end=today)))
    states = _closing_states(db, user.company_id, months)
    return {"items": [
        {key: state[key] for key in ("month", "status", "checklist", "changed_items")}
        for state in states
    ]}


@router.get("/closing/{month}")
def get_monthly_close(month: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return _closing_state(db, user, month)


@router.post("/closing/{month}")
def confirm_monthly_close(month: str, body: CloseInput, user: User = Depends(require_write), db: Session = Depends(get_db)):
    company_id = user.company_id
    db.rollback()  # 인증 조회와 마감 확인의 DB 스냅샷을 분리한다.
    _lock_registrations(db, company_id)
    state = _closing_state(db, user, month)
    if body.revision != state["revision"]:
        raise HTTPException(409, "확인 중 데이터가 변경되었습니다. 최신 체크리스트를 다시 확인하세요.")
    if state["status"] == "closed":
        return state
    if not state["can_confirm"]:
        raise HTTPException(409, "월별 재무 데이터가 정확히 한 건일 때 마감할 수 있습니다.")
    if state["issues"] and not body.note:
        raise HTTPException(400, "미등록 또는 확인 필요 항목이 있는 경우 확인 메모를 입력하세요.")
    row = MonthlyClose(company_id=company_id, month=month, revision=state["revision"], checklist=state["checklist"],
                       confirmed_by_id=user.id, confirmed_by=user.name, note=body.note)
    db.add(row)
    audit(db, user, "MONTHLY_CLOSE_CONFIRM", "monthly_close", month, body.note)
    db.commit()
    return _closing_state(db, user, month)

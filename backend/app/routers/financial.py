"""기업 내부 데이터 관리 및 Excel·CSV·PDF 업로드."""
import csv
import hashlib
import io
import json
import math
import re
from datetime import date, timedelta
from typing import Annotated, Literal
from urllib.parse import quote

import pandas as pd
from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field, WithJsonSchema
from sqlalchemy import String, case, func, update
from sqlalchemy.orm import Session

from ..database import get_db
from ..deps import audit, get_current_user, require_write
from ..models import (
    Company, CustomerMonthly, FinancialMonthly, InternalDataChange, MaterialPurchase, ProductMonthly,
    UploadRecord, User, utcnow,
)
from ..schemas import (
    CustomerMonthlyIn, MaterialPurchaseIn, MonthlyFinancialIn, ProductMonthlyIn,
)
from ..services.financial_assistant import build_answer, question_month
from ..services.financial_export import XLSX_MEDIA_TYPE, financial_workbook
from ..services.financial_pdf import PDF_FIELDS, extract_financial_pdf

KIND_SCHEMA = {
    "financial_monthly": MonthlyFinancialIn,
    "product_monthly": ProductMonthlyIn,
    "customer_monthly": CustomerMonthlyIn,
    "material_purchase": MaterialPurchaseIn,
}

KIND_UNIQ = {
    "product_monthly": "product_name",
    "customer_monthly": "customer_name",
    "material_purchase": "material_name",
}

router = APIRouter(prefix="/api/financial", tags=["financial"])

KIND_MODELS = {
    "financial_monthly": FinancialMonthly,
    "product_monthly": ProductMonthly,
    "customer_monthly": CustomerMonthly,
    "material_purchase": MaterialPurchase,
}

KIND_LABEL = {
    "financial_monthly": "월별 재무",
    "product_monthly": "제품별 실적",
    "customer_monthly": "거래처별 실적",
    "material_purchase": "원자재 구매",
}

MONTH_PATTERN = re.compile(r"(?!0000)[0-9]{4}-(0[1-9]|1[0-2])")
NUMBER_PATTERN = re.compile(
    r"[+-]?(?:(?:[0-9]+|[0-9]{1,3}(?:,[0-9]{3})+)(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?"
)
TEMPLATE_HEADERS = {
    "month": "기준 월 (YYYY-MM)",
    "revenue": "매출액 (원)",
    "operating_profit": "영업이익 (원)",
    "raw_material_cost": "원자재비 (원)",
    "labor_cost": "인건비 (원)",
    "other_cost": "기타비용 (원)",
    "export_amount": "수출액 (원화 환산)",
    "import_amount": "수입액 (원화 환산)",
    "fx_avg_rate": "월평균 원/달러 환율 (원/USD)",
    "product_name": "제품명",
    "cost": "원가 (원)",
    "customer_name": "거래처명",
    "country": "국가",
    "material_name": "원자재명",
    "amount_krw": "구매 금액 (원화 환산)",
    "currency": "결제 통화",
}
TEMPLATE_GUIDE = {
    "month": "데이터가 귀속되는 월을 YYYY-MM으로 입력합니다.",
    "revenue": "월별 총매출과 거래처별 매출은 같은 매출 인식 기준으로 입력합니다.",
    "export_amount": "매출에 포함된 수출액을 원화로 입력합니다. 매출 대비 수출 비중의 분자입니다.",
    "import_amount": "월별 수입액을 원화로 입력합니다.",
    "fx_avg_rate": "해당 월의 미국 달러 1달러당 원화 평균값입니다.",
    "amount_krw": "결제 통화와 관계없이 원화로 환산된 구매 금액을 입력합니다.",
    "currency": "실제 결제 통화의 세 글자 코드입니다. 예: KRW, USD, JPY",
}

TEMPLATE = pd.DataFrame(columns=[
    "month", "revenue", "operating_profit", "raw_material_cost",
    "labor_cost", "other_cost", "export_amount", "import_amount", "fx_avg_rate",
])
TEMPLATE.loc[0] = ["2026-10", 9000000000, 900000000, 5200000000, 1200000000,
                   1680000000, 5600000000, 3400000000, 1420.0]
TEMPLATE.loc[1] = ["2026-11", 8800000000, 850000000, 5100000000, 1180000000,
                   1650000000, 5500000000, 3300000000, 1435.0]
DETAIL_EXAMPLES = {
    "product_monthly": ["2026-11", "예시 제품", 1500000, 900000],
    "customer_monthly": ["2026-11", "예시 거래처", "KR", 1500000],
    "material_purchase": ["2026-11", "예시 원자재", 900000, "USD"],
}


def _validate_month(month: str) -> None:
    if not MONTH_PATTERN.fullmatch(month):
        raise HTTPException(400, "월은 YYYY-MM 형식의 유효한 연월이어야 합니다.")


def _lock_registrations(db: Session, company_id: int) -> None:
    # 한 기업의 직접 입력·삭제·업로드를 DB에서 직렬화하여 검증 후 변경된 값을 덮어쓰지 않는다.
    db.execute(update(Company).where(Company.id == company_id).values(id=Company.id))


def _registration(row) -> dict:
    return {
        "registered_at": row.registered_at.isoformat() + "Z" if row.registered_at else None,
        "registration_method": row.registration_method,
    }


def _data_values(kind: str, row) -> dict:
    schema = KIND_SCHEMA[kind]
    identity = {"month", KIND_UNIQ.get(kind)}
    return {field: getattr(row, field) for field in schema.model_fields if field not in identity}


def _record_change(db: Session, user: User, kind: str, row, before: dict | None, *,
                   deleted: bool = False, upload_id: int | None = None, restored: bool = False) -> None:
    after = {} if deleted else _data_values(kind, row)
    original = before or {}
    fields = {field: {"before": original.get(field), "after": after.get(field)}
              for field in dict.fromkeys([*original, *after]) if original.get(field) != after.get(field)}
    if fields:
        identity = KIND_UNIQ.get(kind)
        action = "restored" if restored else "deleted" if deleted else "updated" if before is not None else "created"
        method = "restore" if restored else "upload" if upload_id is not None else "manual"
        db.add(InternalDataChange(
            company_id=user.company_id, month=row.month, data_kind=kind,
            name=getattr(row, identity) if identity else "",
            action=action, method=method,
            fields=fields, changed_by=user.name, upload_id=upload_id,
        ))


def _change_query(db: Session, company_id: int | None, month: str):
    return db.query(InternalDataChange, UploadRecord.filename).outerjoin(
        UploadRecord, (UploadRecord.id == InternalDataChange.upload_id)
        & (UploadRecord.company_id == InternalDataChange.company_id)
    ).filter(InternalDataChange.company_id == company_id, InternalDataChange.month == month).order_by(
        InternalDataChange.id.desc())


def _serialize_change(row: InternalDataChange, filename: str | None) -> dict:
    return {"id": row.id, "data_kind": row.data_kind, "name": row.name, "action": row.action,
            "method": row.method, "fields": row.fields, "changed_by": row.changed_by,
            "created_at": row.created_at.isoformat() + "Z", "filename": filename}


@router.get("/changes")
def list_changes(month: str, before_id: int | None = None,
                 user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    _validate_month(month)
    query = _change_query(db, user.company_id, month)
    if before_id is not None:
        query = query.filter(InternalDataChange.id < before_id)
    rows = query.limit(51).all()
    return {
        "items": [_serialize_change(row, filename) for row, filename in rows[:50]],
        "next_before_id": rows[49][0].id if len(rows) > 50 else None,
    }


class RestoreConfirmation(BaseModel):
    preview_token: str = Field(pattern=r"^[0-9a-f]{64}$")
    replace_existing: bool = False


@router.get("/changes/{change_id}/restore")
def preview_restore(change_id: int, user: User = Depends(require_write), db: Session = Depends(get_db)):
    preview, _, _ = _restore_plan(db, user.company_id, change_id)
    return preview


@router.post("/changes/{change_id}/restore")
def restore_deleted_record(change_id: int, body: RestoreConfirmation,
                           user: User = Depends(require_write), db: Session = Depends(get_db)):
    _lock_registrations(db, user.company_id)
    preview, values, row = _restore_plan(db, user.company_id, change_id, for_update=True)
    if preview["preview_token"] != body.preview_token:
        raise HTTPException(409, "미리보기 이후 실적이 바뀌었습니다. 현재 값을 다시 확인하세요.")
    if preview["status"] == "unchanged":
        return {"id": row.id, "status": "unchanged"}
    if row is not None and not body.replace_existing:
        raise HTTPException(409, "이미 등록된 실적이 있습니다. 현재 값과 비교한 뒤 복원을 확정하세요.")

    kind = preview["data_kind"]
    before = _data_values(kind, row) if row is not None else None
    if row is None:
        row = KIND_MODELS[kind](company_id=user.company_id, **values)
        db.add(row)
    else:
        for field, value in values.items():
            setattr(row, field, value)
    row.registered_at, row.registration_method = utcnow(), "restore"
    db.flush()
    restored_id = row.id
    _record_change(db, user, kind, row, before, restored=True)
    audit(db, user, "DATA_RESTORE", kind, restored_id, f"삭제 이력 {change_id} · 기준 월 {row.month}")
    if kind == "financial_monthly":
        from ..services.analysis_engine import run_pipeline
        run_pipeline(db, user.company_id)
    db.commit()
    return {"id": restored_id, "status": "restored"}


def _customer_reconciliations(db: Session, company_id: int | None, months: list[str]) -> dict:
    financial = {
        month: (count, revenue, complete)
        for month, count, revenue, complete in db.query(
            FinancialMonthly.month, func.count(), func.max(FinancialMonthly.revenue),
            func.max(FinancialMonthly.customer_revenue_complete),
        ).filter(
            FinancialMonthly.company_id == company_id, FinancialMonthly.month.in_(months),
        ).group_by(FinancialMonthly.month)
    }
    customer_totals = dict(db.query(CustomerMonthly.month, func.sum(CustomerMonthly.revenue)).filter(
        CustomerMonthly.company_id == company_id, CustomerMonthly.month.in_(months),
    ).group_by(CustomerMonthly.month).all())
    return {
        month: _reconciliation_result(*financial.get(month, (0, None, False)), customer_totals.get(month))
        for month in months
    }


def _customer_reconciliation(db: Session, company_id: int | None, month: str) -> dict:
    return _customer_reconciliations(db, company_id, [month])[month]


def _reconciliation_result(count: int, revenue: float | None, complete: bool, customer_total: float | None) -> dict:
    monthly_total = round(revenue) if count == 1 else None
    customer_total = round(customer_total) if customer_total is not None else None
    complete = count == 1 and bool(complete)
    difference = monthly_total - customer_total if monthly_total is not None and customer_total is not None else None
    if count > 1:
        status = "ambiguous"
    elif difference is None:
        status = "missing"
    elif not complete:
        status = "unconfirmed"
    else:
        status = "matched" if difference == 0 else "mismatch"
    return {"monthly_total": monthly_total, "customer_total": customer_total, "difference": difference,
            "complete": complete, "can_confirm": difference is not None, "status": status}


class FinancialQuestion(BaseModel):
    month: str
    question: str = Field(min_length=1, max_length=300)


@router.post("/assistant")
def ask_financial_assistant(body: FinancialQuestion, user: User = Depends(get_current_user),
                            db: Session = Depends(get_db)):
    """로그인한 기업의 월별 대사 결과와 변경 이력을 읽는다."""
    if user.company_id is None:
        raise HTTPException(400, "소속 기업이 없습니다. 기업을 등록하거나 초대를 수락하세요.")
    _validate_month(body.month)
    question = body.question.strip()
    if not question:
        raise HTTPException(400, "확인할 질문을 입력하세요.")
    try:
        month = question_month(question, body.month)
    except ValueError as error:
        raise HTTPException(400, str(error)) from None

    reconciliation = _customer_reconciliation(db, user.company_id, month)
    query = _change_query(db, user.company_id, month)
    recent = [_serialize_change(row, filename) for row, filename in query.limit(5).all()]
    candidates = query.filter(InternalDataChange.data_kind.in_(("financial_monthly", "customer_monthly"))).limit(50)
    revenue_changes = [_serialize_change(row, filename) for row, filename in candidates if "revenue" in (row.fields or {})][:5]
    # 외부 질의 전에 조회 트랜잭션을 닫는다.
    db.rollback()
    return build_answer(question, month, reconciliation, recent, revenue_changes)


class CustomerCoverage(BaseModel):
    complete: bool


@router.put("/customer-coverage/{month}")
def set_customer_coverage(month: str, body: CustomerCoverage, user: User = Depends(require_write),
                          db: Session = Depends(get_db)):
    _validate_month(month)
    _lock_registrations(db, user.company_id)
    rows = db.query(FinancialMonthly).filter_by(company_id=user.company_id, month=month).with_for_update().limit(2).all()
    if len(rows) != 1:
        raise HTTPException(409, "월별 재무 데이터가 한 건일 때 거래처 집계 범위를 지정할 수 있습니다.")
    if body.complete:
        customer = db.query(CustomerMonthly.id).filter(
            CustomerMonthly.company_id == user.company_id, CustomerMonthly.month == month).with_for_update().first()
        if customer is None:
            raise HTTPException(409, "거래처 매출을 먼저 등록하세요.")
    if rows[0].customer_revenue_complete != body.complete:
        rows[0].customer_revenue_complete = body.complete
        audit(db, user, "CUSTOMER_COVERAGE_UPDATE", "financial_monthly", month,
              "전체 거래처 집계" if body.complete else "거래처 집계 범위 미확인")
    db.commit()
    return _customer_reconciliation(db, user.company_id, month)


def _monthly_registration_checks(db: Session, company_id: int | None, months: list[str]) -> dict:
    result = {month: {} for month in months}
    for kind, model in KIND_MODELS.items():
        name = KIND_UNIQ.get(kind)
        count = func.count()
        needs_review = count > 1 if name is None else func.max(case(
            (func.lower(func.trim(getattr(model, name))).in_(("", "nan")), 1), else_=0,
        ))
        rows = {
            month: {"count": total, "needs_review": bool(review)}
            for month, total, review in db.query(model.month, count, needs_review).filter(
                model.company_id == company_id, model.month.in_(months),
            ).group_by(model.month)
        }
        for month in months:
            result[month][kind] = rows.get(month, {"count": 0, "needs_review": False})
    return result


@router.get("/summary")
def month_summary(month: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    _validate_month(month)
    result = _monthly_registration_checks(db, user.company_id, [month])[month]
    for kind, model in KIND_MODELS.items():
        query = db.query(model).filter(model.company_id == user.company_id, model.month == month)
        latest = query.filter(model.registered_at.is_not(None)).order_by(
            model.registered_at.desc(), model.id.desc()).first()
        if latest:
            result[kind].update(_registration(latest))
    result["reconciliation"] = _customer_reconciliation(db, user.company_id, month)
    return result


@router.get("/monthly")
def list_monthly(months: int = 36, month: str | None = None, user: User = Depends(get_current_user),
                 db: Session = Depends(get_db)):
    query = db.query(FinancialMonthly).filter(FinancialMonthly.company_id == user.company_id)
    if month is not None:
        _validate_month(month)
        query = query.filter(FinancialMonthly.month == month)
    rows = query.order_by(FinancialMonthly.month.desc(), FinancialMonthly.id).limit(months).all()
    return [
        {"id": r.id, "month": r.month, "revenue": r.revenue,
         "operating_profit": r.operating_profit, "raw_material_cost": r.raw_material_cost,
         "labor_cost": r.labor_cost, "other_cost": r.other_cost,
         "export_amount": r.export_amount, "import_amount": r.import_amount,
         "fx_avg_rate": r.fx_avg_rate, **_registration(r)}
        for r in rows
    ]


@router.post("/monthly")
def upsert_monthly(body: Annotated[dict, WithJsonSchema(MonthlyFinancialIn.model_json_schema())],
                   user: User = Depends(require_write),
                   db: Session = Depends(get_db)):
    values = _manual_values("financial_monthly", body)
    month = values["month"]
    _lock_registrations(db, user.company_id)
    row = _manual_target(db, user.company_id, "financial_monthly", values)
    _check_expected_record(body, row)
    before = _data_values("financial_monthly", row) if row else None
    if row:
        for k, v in values.items():
            setattr(row, k, v)
        action = "FINANCIAL_UPDATE"
    else:
        row = FinancialMonthly(company_id=user.company_id, **values)
        db.add(row)
        action = "FINANCIAL_CREATE"
    row.registered_at, row.registration_method = utcnow(), "manual"
    audit(db, user, action, "financial_monthly", month, f"매출 {values['revenue']:,.0f}원")
    db.flush()
    _record_change(db, user, "financial_monthly", row, before)
    # 데이터 변경 → 자동 분석 파이프라인 실행 (백그라운드가 아닌 동기 실행, 데모 규모상 충분)
    from ..services.analysis_engine import run_pipeline
    pipe = run_pipeline(db, user.company_id, trigger="upload")
    db.commit()
    return {"id": row.id, "month": row.month, "pipeline": pipe}


@router.delete("/monthly/{month}")
def delete_monthly(month: str, user: User = Depends(require_write),
                   db: Session = Depends(get_db)):
    _validate_month(month)
    _lock_registrations(db, user.company_id)
    row = db.query(FinancialMonthly).filter(
        FinancialMonthly.company_id == user.company_id,
        FinancialMonthly.month == month).with_for_update().first()
    if not row:
        raise HTTPException(404, "해당 월 데이터를 찾을 수 없습니다.")
    _record_change(db, user, "financial_monthly", row, _data_values("financial_monthly", row), deleted=True)
    db.delete(row)
    audit(db, user, "FINANCIAL_DELETE", "financial_monthly", month)
    db.commit()
    return {"ok": True}


@router.get("/records/{data_kind}")
def list_records(data_kind: str, month: str | None = None,
                 page: Annotated[int | None, Query(ge=1)] = None,
                 page_size: Annotated[int, Query(ge=1, le=200)] = 200,
                 user: User = Depends(get_current_user),
                 db: Session = Depends(get_db)):
    """페이지를 지정하면 전체 건수와 함께 반환하고, 생략하면 기존 배열 응답을 사용한다."""
    model = KIND_MODELS.get(data_kind)
    if not model or data_kind == "financial_monthly":
        raise HTTPException(400, f"지원하지 않는 데이터 종류입니다: {data_kind}")
    q = db.query(model).filter(model.company_id == user.company_id)
    if month is not None:
        _validate_month(month)
        q = q.filter(model.month == month)
    ordered = q.order_by(model.month.desc(), model.id)
    if page is None:
        rows = ordered.limit(200).all()
    else:
        total = q.count()
        total_pages = max(1, (total + page_size - 1) // page_size)
        rows = ordered.offset((page - 1) * page_size).limit(page_size).all() if page <= total_pages else []
    items = [
        {**{c.name: getattr(r, c.name) for c in model.__table__.columns
            if c.name not in ("company_id", "registered_at", "registration_method")}, **_registration(r)}
        for r in rows
    ]
    if page is None:
        return items
    return {"items": items, "total": total, "page": page, "page_size": page_size, "total_pages": total_pages}


@router.post("/records/{data_kind}")
def upsert_record(data_kind: str, body: dict,
                  user: User = Depends(require_write),
                  db: Session = Depends(get_db)):
    """제품별/거래처별/원자재 데이터 단건 등록·수정 (month + 명칭 기준 upsert)"""
    model = KIND_MODELS.get(data_kind)
    uniq = KIND_UNIQ.get(data_kind)
    if not model or not uniq:
        raise HTTPException(400, f"지원하지 않는 데이터 종류입니다: {data_kind}")
    values = _manual_values(data_kind, body)
    month, name_val = values["month"], values[uniq]
    _lock_registrations(db, user.company_id)
    row = _manual_target(db, user.company_id, data_kind, values)
    _check_expected_record(body, row)
    before = _data_values(data_kind, row) if row else None
    if row:
        for k, v in values.items():
            setattr(row, k, v)
        action = f"{data_kind.upper()}_UPDATE"
    else:
        row = model(company_id=user.company_id, **values)
        db.add(row)
        action = f"{data_kind.upper()}_CREATE"
    row.registered_at, row.registration_method = utcnow(), "manual"
    audit(db, user, action, data_kind, f"{month}/{name_val}")
    db.flush()
    _record_change(db, user, data_kind, row, before)
    db.commit()
    db.refresh(row)
    return {"id": row.id, "ok": True}


@router.delete("/records/{data_kind}/{record_id}")
def delete_record(data_kind: str, record_id: int,
                  user: User = Depends(require_write),
                  db: Session = Depends(get_db)):
    model = KIND_MODELS.get(data_kind)
    if not model or data_kind == "financial_monthly":
        raise HTTPException(400, f"지원하지 않는 데이터 종류입니다: {data_kind}")
    _lock_registrations(db, user.company_id)
    row = db.query(model).filter(
        model.id == record_id, model.company_id == user.company_id).with_for_update().first()
    if not row:
        raise HTTPException(404, "데이터를 찾을 수 없습니다.")
    _record_change(db, user, data_kind, row, _data_values(data_kind, row), deleted=True)
    db.delete(row)
    audit(db, user, f"{data_kind.upper()}_DELETE", data_kind, record_id)
    db.commit()
    return {"ok": True}


def _serialize_upload(row: UploadRecord) -> dict:
    return {"id": row.id, "filename": row.filename, "file_type": row.file_type,
            "data_kind": row.data_kind, "data_kind_label": KIND_LABEL.get(row.data_kind, row.data_kind),
            "status": row.status, "row_count": row.row_count, "warnings": row.warnings,
            "inserted": row.inserted_count, "updated": row.updated_count,
            "unchanged": row.unchanged_count, "error_count": row.error_count,
            "error": row.error, "uploaded_by": row.uploaded_by,
            "created_at": row.created_at.isoformat() + "Z" if row.created_at else ""}


@router.get("/uploads")
def list_uploads(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    rows = db.query(UploadRecord).filter_by(company_id=user.company_id).order_by(
        UploadRecord.created_at.desc(), UploadRecord.id.desc()).limit(50)
    return [_serialize_upload(row) for row in rows]


def _completed_upload(db: Session, company_id: int | None, upload_id: int) -> UploadRecord:
    record = db.query(UploadRecord).filter_by(id=upload_id, company_id=company_id, status="완료").first()
    if record is None:
        raise HTTPException(404, "완료된 업로드 기록을 찾을 수 없습니다.")
    return record


@router.get("/uploads/{upload_id}/results")
def upload_results(upload_id: int, before_id: Annotated[int | None, Query(ge=1)] = None,
                   user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    record = _completed_upload(db, user.company_id, upload_id)
    query = db.query(InternalDataChange).filter_by(company_id=user.company_id, upload_id=record.id, data_kind=record.data_kind)
    months = query.with_entities(InternalDataChange.month).distinct().order_by(InternalDataChange.month).all()
    if before_id is not None:
        query = query.filter(InternalDataChange.id < before_id)
    changes = query.order_by(InternalDataChange.id.desc()).limit(51).all()
    return {
        "upload": _serialize_upload(record),
        "months": [month for month, in months],
        "items": [{**_serialize_change(change, record.filename), "month": change.month} for change in changes[:50]],
        "next_before_id": changes[49].id if len(changes) > 50 else None,
    }


@router.get("/uploads/{upload_id}/results/{change_id}/current")
def upload_current_record(upload_id: int, change_id: int, user: User = Depends(require_write),
                          db: Session = Depends(get_db)):
    upload = _completed_upload(db, user.company_id, upload_id)
    change = db.query(InternalDataChange).filter_by(
        id=change_id, company_id=user.company_id, upload_id=upload.id, data_kind=upload.data_kind).first()
    if change is None or change.data_kind not in KIND_SCHEMA:
        raise HTTPException(404, "이 업로드의 등록 항목을 찾을 수 없습니다.")
    kind = change.data_kind
    values = {"month": change.month}
    if name := KIND_UNIQ.get(kind):
        values[name] = change.name
    current = _manual_target(db, user.company_id, kind, values, for_update=False)
    if current is None:
        raise HTTPException(404, "현재 실적 목록에 이 항목이 없습니다. 업로드 당시 기록은 계속 볼 수 있습니다.")
    return {"data_kind": kind, "row": {"id": current.id, **{
        field: getattr(current, field) for field in KIND_SCHEMA[kind].model_fields
    }}}


@router.get("/template")
def download_template(data_kind: str = "financial_monthly"):
    if data_kind not in KIND_MODELS:
        raise HTTPException(400, "지원하지 않는 데이터 종류입니다.")
    fields = KIND_SCHEMA[data_kind].model_fields
    required = _required_cols(data_kind)
    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl") as w:
        pd.DataFrame(columns=[TEMPLATE_HEADERS[field] for field in fields]).to_excel(w, index=False, sheet_name="데이터 입력")
        guide = [{"컬럼명": TEMPLATE_HEADERS[field], "기존 영문명": field,
                  "필수": "예" if field in required else "선택", "입력 기준": TEMPLATE_GUIDE.get(field, "")}
                 for field in fields]
        pd.DataFrame(guide).to_excel(w, index=False, sheet_name="입력 안내")
        examples = TEMPLATE if data_kind == "financial_monthly" else pd.DataFrame(
            [DETAIL_EXAMPLES[data_kind]], columns=list(fields))
        examples.rename(columns=TEMPLATE_HEADERS).to_excel(w, index=False, sheet_name="데모 입력 예시")
    buf.seek(0)
    return StreamingResponse(
        buf, media_type=XLSX_MEDIA_TYPE,
        headers={"Content-Disposition": "attachment; filename=dayribbon_upload_template.xlsx"})


@router.get("/export")
def export_records(month: str, data_kind: str, user: User = Depends(get_current_user),
                   db: Session = Depends(get_db)):
    """기준 월에 등록된 같은 기업의 실적을 페이지 구분 없이 내려받는다."""
    _validate_month(month)
    model = KIND_MODELS.get(data_kind)
    if model is None:
        raise HTTPException(400, "지원하지 않는 데이터 종류입니다.")
    if user.company_id is None:
        raise HTTPException(400, "소속 기업이 없습니다. 기업을 등록하거나 초대를 수락하세요.")

    fields = list(KIND_SCHEMA[data_kind].model_fields)
    columns = [(TEMPLATE_HEADERS[field], None) for field in fields]
    margin_label = {"financial_monthly": "영업이익률 (%)", "product_monthly": "제품 수익률 (%)"}.get(data_kind)
    if margin_label:
        columns.append((margin_label, "0.0%"))
    columns.extend([("마지막 등록 (한국시간)", None), ("등록 방식", None)])
    query = db.query(model).filter_by(company_id=user.company_id, month=month).order_by(model.id)

    def record_values():
        methods = {"manual": "직접 입력", "upload": "파일 업로드", "restore": "복원"}
        for row in query.yield_per(500):
            values = tuple(getattr(row, field) for field in fields)
            if margin_label:
                profit = row.operating_profit if data_kind == "financial_monthly" else row.revenue - row.cost
                values += (profit / row.revenue if row.revenue else None,)
            registered_at = row.registered_at + timedelta(hours=9) if row.registered_at else None
            yield (*values, registered_at, methods.get(row.registration_method))

    label = KIND_LABEL[data_kind]
    filename = quote(f"{month}_{label.replace(' ', '')}.xlsx")
    return StreamingResponse(
        financial_workbook(label, columns, record_values()),
        media_type=XLSX_MEDIA_TYPE,
        headers={
            "Content-Disposition": f"attachment; filename=dayribbon_{month}_{data_kind}.xlsx; filename*=UTF-8''{filename}",
            "Cache-Control": "private, no-store",
        },
    )


MAX_UPLOAD_BYTES = 20 * 1024 * 1024  # 20MB


def _read_upload(file: UploadFile, kind: str, pdf_values: str | None) -> tuple[pd.DataFrame, str, dict | None]:
    name = (file.filename or "").lower()
    content = file.file.read(MAX_UPLOAD_BYTES + 1)
    if len(content) > MAX_UPLOAD_BYTES:
        raise HTTPException(413, f"파일 크기가 {MAX_UPLOAD_BYTES // (1024*1024)}MB를 초과합니다.")
    digest = hashlib.sha256(content).hexdigest()
    if name.endswith(".pdf"):
        if kind != "financial_monthly":
            raise HTTPException(400, "PDF 업로드는 월별 재무에서만 지원합니다.")
        try:
            pdf = extract_financial_pdf(content)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from None
        values = {field: source["value"] for field, source in pdf["fields"].items()}
        if pdf_values is not None:
            try:
                edits = json.loads(pdf_values)
            except (ValueError, RecursionError):
                raise HTTPException(400, "PDF 금액 수정값을 읽을 수 없습니다.") from None
            if (not isinstance(edits, dict) or not edits.keys() <= PDF_FIELDS.keys()
                    or any(not isinstance(value, str) or len(value) > 40 for value in edits.values())):
                raise HTTPException(400, "PDF 금액 수정값의 항목이나 형식이 올바르지 않습니다.")
            values.update(edits)
        row = {"month": pdf["month"], **{field: values.get(field) for field in PDF_FIELDS}}
        return pd.DataFrame([row], index=[pdf["page"]], dtype=object), digest, pdf
    if pdf_values is not None:
        raise HTTPException(400, "PDF 금액 수정값은 PDF 파일에만 사용할 수 있습니다.")
    if name.endswith(".csv"):
        for enc in ("utf-8-sig", "cp949"):
            try:
                decoded = content.decode(enc)
            except UnicodeDecodeError:
                continue
            return _read_csv(decoded), digest, None
        raise HTTPException(400, "CSV 파일의 인코딩(UTF-8/CP949)을 확인하세요.")
    if name.endswith(".xlsx"):
        try:
            df = pd.read_excel(io.BytesIO(content), engine="openpyxl", dtype=object, keep_default_na=False)
        except Exception:
            raise HTTPException(400, "Excel 파일을 읽을 수 없습니다. .xlsx 파일을 확인하세요.")
        df.index += 2
        return df, digest, None
    raise HTTPException(400, "지원하지 않는 파일 형식입니다. .csv, .xlsx 또는 월별 재무용 .pdf 파일을 선택하세요.")


def _read_csv(content: str) -> pd.DataFrame:
    reader = csv.reader(io.StringIO(content, newline=""), strict=True)
    rows, row_numbers, wide_rows = [], [], set()
    row_number = 1
    try:
        columns = next(reader, [])
        while True:
            row_number = reader.line_num + 1
            cells = next(reader, None)
            if cells is None:
                break
            if len(cells) > len(columns):
                wide_rows.add(row_number)
            rows.append(cells[:len(columns)] + [None] * max(0, len(columns) - len(cells)))
            row_numbers.append(row_number)
    except csv.Error:
        raise HTTPException(400, f"{row_number}행을 읽을 수 없습니다. CSV의 쉼표와 따옴표를 확인하세요.")
    if not columns:
        raise HTTPException(400, "CSV의 첫 행에 열 이름을 입력하세요.")
    df = pd.DataFrame(rows, columns=columns, index=row_numbers, dtype=object)
    df.attrs["wide_rows"] = wide_rows
    return df


COL_ALIAS = {
    **{label: field for field, label in TEMPLATE_HEADERS.items()},
    "월": "month", "월별": "month", "기간": "month",
    "매출": "revenue", "매출액": "revenue", "영업이익": "operating_profit",
    "원자재비": "raw_material_cost", "원자재": "raw_material_cost",
    "인건비": "labor_cost", "기타비용": "other_cost",
    "수출액": "export_amount", "수입액": "import_amount", "환율": "fx_avg_rate",
    "제품명": "product_name", "제품": "product_name",
    "거래처": "customer_name", "거래처명": "customer_name", "국가": "country",
    "원자재명": "material_name", "원자재품목": "material_name",
    "금액": "amount_krw", "비용": "amount_krw", "원가": "cost", "통화": "currency",
}


def _required_cols(data_kind: str) -> set:
    return {field for field, info in KIND_SCHEMA[data_kind].model_fields.items() if info.is_required()}


def _validate_values(kind: str, raw_values: dict) -> tuple[dict, list]:
    values, problems = {}, []
    required = _required_cols(kind)
    model = KIND_MODELS[kind]
    for field in KIND_SCHEMA[kind].model_fields:
        raw = raw_values.get(field)
        value = raw.strip() if isinstance(raw, str) else raw
        if value is None or value == "":
            if field in required:
                problems.append({"field": field, "message": "필수값이 비어 있습니다."})
            continue
        column = model.__table__.columns[field]
        if field == "month" and (not isinstance(value, str) or not MONTH_PATTERN.fullmatch(value)):
            problems.append({"field": field, "message": "YYYY-MM 형식의 유효한 연월을 입력하세요."})
            continue
        if isinstance(column.type, String):
            if not isinstance(value, str):
                problems.append({"field": field, "message": "문자열을 입력하세요."})
                continue
            if len(value) > column.type.length:
                problems.append({"field": field, "message": f"{column.type.length}자 이내로 입력하세요."})
                continue
        else:
            text = str(value)
            if not NUMBER_PATTERN.fullmatch(text) or not math.isfinite(value := float(text.replace(",", ""))):
                problems.append({"field": field, "message": "유한한 숫자를 입력하세요."})
                continue
        values[field] = value
    return values, problems


def _manual_values(kind: str, body: dict) -> dict:
    values, problems = _validate_values(kind, body)
    if problems:
        message = " / ".join(f"{TEMPLATE_HEADERS[issue['field']]} {issue['message']}" for issue in problems)
        raise HTTPException(400, message)
    return values


def _record_key(kind: str, values: dict) -> tuple:
    name = KIND_UNIQ.get(kind)
    return (values["month"], values[name]) if name else (values["month"],)


def _stored_key(kind: str, row) -> tuple:
    name = KIND_UNIQ.get(kind)
    return (row.month, getattr(row, name)) if name else (row.month,)


def _check_expected_record(body: dict, row) -> None:
    if "expected_record_id" not in body:
        return
    expected_id = body["expected_record_id"]
    if expected_id is None:
        if row is not None:
            raise HTTPException(409, {
                "code": "record_exists", "record_id": row.id, "message": "같은 식별값의 데이터가 이미 있습니다.",
            })
        return
    if type(expected_id) is not int or expected_id < 1:
        raise HTTPException(400, "수정 대상 ID가 올바르지 않습니다.")
    if row is None or row.id != expected_id:
        raise HTTPException(409, "수정 대상이 바뀌었습니다. 목록을 새로 확인하세요.")


def _manual_target(db: Session, company_id: int, kind: str, values: dict, *, for_update: bool = True):
    model = KIND_MODELS[kind]
    key = _record_key(kind, values)
    query = db.query(model).filter_by(company_id=company_id, month=values["month"])
    if name := KIND_UNIQ.get(kind):
        query = query.filter(getattr(model, name) == values[name])
    # DB의 문자열 정렬 규칙과 관계없이 기존 식별값 비교 방식을 유지한다.
    if for_update:
        query = query.with_for_update()
    matches = [row for row in query if _stored_key(kind, row) == key]
    if len(matches) > 1:
        raise HTTPException(409, "기존 데이터에 같은 식별값이 여러 건 있습니다.")
    return matches[0] if matches else None


def _restore_plan(db: Session, company_id: int, change_id: int, *, for_update: bool = False) -> tuple[dict, dict, object | None]:
    deleted = db.query(InternalDataChange).filter_by(id=change_id, company_id=company_id, action="deleted").first()
    if deleted is None or deleted.data_kind not in KIND_SCHEMA:
        raise HTTPException(404, "복원할 삭제 기록을 찾을 수 없습니다.")
    kind = deleted.data_kind
    before_delete = {
        field: values["before"]
        for field, values in (deleted.fields or {}).items()
        if field in KIND_SCHEMA[kind].model_fields and isinstance(values, dict) and values.get("before") is not None
    }
    before_delete["month"] = deleted.month
    if identity := KIND_UNIQ.get(kind):
        before_delete[identity] = deleted.name
    values, problems = _validate_values(kind, before_delete)
    if problems:
        raise HTTPException(409, "삭제 이력의 필수 값이나 형식이 올바르지 않아 복원할 수 없습니다.")
    # 삭제 이력에 남은 공백 문자열도 원래 값으로 되돌린다.
    values.update({field: value for field, value in before_delete.items() if isinstance(value, str)
                   and isinstance(KIND_MODELS[kind].__table__.columns[field].type, String)})

    current = _manual_target(db, company_id, kind, values, for_update=for_update)
    changes = {
        field: {"before": getattr(current, field, None), "after": value}
        for field, value in values.items() if field not in ("month", KIND_UNIQ.get(kind))
    }
    status = "new" if current is None else (
        "conflict" if any(item["before"] != item["after"] for item in changes.values()) else "unchanged"
    )
    snapshot = [company_id, change_id, values, current.id if current else None,
                _registration(current) if current else None, changes]
    token = hashlib.sha256(json.dumps(snapshot, ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest()
    return {"change_id": deleted.id, "data_kind": kind, "data_kind_label": KIND_LABEL[kind],
            "month": deleted.month, "name": deleted.name, "status": status,
            "fields": changes, "preview_token": token}, values, current


def _upload_row_error(row_number: int, kind: str, values: dict, fields: list) -> dict:
    name_field = KIND_UNIQ.get(kind)
    month = values.get("month")
    name = values.get(name_field) if name_field else KIND_LABEL[kind]
    return {"row": row_number, "month": str(month)[:32] if month is not None else None,
            "name": str(name)[:200] if name is not None else None, "fields": fields}


def _prepare_df(df: pd.DataFrame, data_kind: str) -> tuple[list, list, list, int]:
    """파일의 행을 검증하고 등록에 사용할 필드만 반환한다."""
    field_names = list(KIND_SCHEMA[data_kind].model_fields)
    required = _required_cols(data_kind)
    df = df.rename(columns=lambda col: COL_ALIAS.get(str(col).strip(), str(col).strip()))
    for field in field_names:
        if list(df.columns).count(field) > 1 or any(
            COL_ALIAS.get(base, base) == field
            for col in df.columns
            if (base := re.sub(r"\.[0-9]+$", "", str(col))) != col
        ):
            raise HTTPException(400, f"같은 의미의 컬럼이 중복되었습니다: {field}")
    missing = required - set(df.columns)
    if missing:
        raise HTTPException(400, f"필수 컬럼이 없습니다: {', '.join(sorted(missing))}. 양식을 확인하세요.")
    if df.empty:
        raise HTTPException(400, "파일에 등록할 데이터가 없습니다.")

    columns = [field for field in field_names if field in df.columns]
    ignored = [str(col) for col in df.columns if col not in field_names]
    warnings = [f"사용하지 않는 컬럼을 제외했습니다: {', '.join(ignored)}"] if ignored else []
    errors, parsed = [], []
    seen = {}
    duplicates = 0
    key_field = KIND_UNIQ.get(data_kind, "month")
    wide_rows = df.attrs.get("wide_rows", set())

    for row_number, *cells in df[columns].itertuples(index=True, name=None):
        raw_values = dict(zip(columns, cells))
        raw_month = raw_values.get("month")
        if isinstance(raw_month, date):
            raw_values["month"] = f"{raw_month.year:04d}-{raw_month.month:02d}"
        # Excel에서 숫자로 저장된 명칭 셀도 이전 양식과 호환되도록 문자로 읽는다.
        for field in ("product_name", "customer_name", "material_name", "country", "currency"):
            raw = raw_values.get(field)
            if type(raw) in (int, float) and math.isfinite(raw):
                raw_values[field] = str(raw)
        values, problems = _validate_values(data_kind, raw_values)
        if row_number in wide_rows:
            problems.append({"field": "열 개수", "message": "제목보다 많은 값이 있습니다. 쉼표로 구분된 금액은 따옴표로 감싸세요."})
        if problems:
            errors.append(_upload_row_error(row_number, data_kind, raw_values, problems))
            continue

        key = _record_key(data_kind, values)
        if key in seen:
            first_number, first_values = seen[key]
            if first_values == values:
                duplicates += 1
            else:
                errors.append(_upload_row_error(row_number, data_kind, values, [{
                    "field": key_field, "message": f"{first_number}행과 식별값이 같지만 내용이 다릅니다.",
                }]))
            continue
        seen[key] = (row_number, values)
        parsed.append((row_number, values))

    if duplicates:
        warnings.append(f"내용이 같은 중복 행 {duplicates}건을 제외했습니다.")
    return parsed, errors, warnings, duplicates


def _inspect_upload(db: Session, company_id: int, kind: str, df: pd.DataFrame,
                    digest: str, *, for_update: bool = False) -> tuple[dict, list]:
    parsed, errors, warnings, duplicates = _prepare_df(df, kind)
    model = KIND_MODELS[kind]
    name = KIND_UNIQ.get(kind)
    months = sorted({values["month"] for _, values in parsed})
    current = {}
    ambiguous = set()
    for start in range(0, len(months), 400):
        query = db.query(model).filter(model.company_id == company_id,
                                       model.month.in_(months[start:start + 400])).order_by(model.id)
        if for_update:
            query = query.with_for_update()
        for row in query:
            key = _stored_key(kind, row)
            if key in current:
                ambiguous.add(key)
            current.setdefault(key, row)

    changes, plan, sample = [], [], []
    counts = {"inserted": 0, "updated": 0, "unchanged": 0}
    fingerprint = hashlib.sha256(json.dumps([company_id, kind, digest]).encode("utf-8"))
    for row_number, values in parsed:
        month = values["month"]
        key = _record_key(kind, values)
        if key in ambiguous:
            errors.append(_upload_row_error(row_number, kind, values, [{
                "field": name or "month", "message": "기존 데이터에 같은 식별값이 여러 건 있습니다.",
            }]))
            continue
        existing = current.get(key)
        before = {field: getattr(existing, field) for field in values} if existing else None
        changed = {
            field: {"before": before[field], "after": value}
            for field, value in values.items()
            if before is not None and before[field] != value
        }
        action = "inserted" if existing is None else "updated" if changed else "unchanged"
        counts[action] += 1
        plan.append((existing, values, action))
        if len(sample) < 10:
            sample.append(values)
        fingerprint.update(json.dumps(
            [row_number, existing.id if existing else None, before, values],
            ensure_ascii=False, sort_keys=True).encode("utf-8"))
        if action == "updated" and len(changes) < 50:
            changes.append({"row": row_number, "month": month, "name": values.get(name), "fields": changed})

    return {
        "row_count": len(df),
        "duplicate_count": duplicates,
        "columns": list(dict.fromkeys(field for values in sample for field in values)),
        "preview": sample,
        "changes": changes,
        "errors": sorted(errors, key=lambda error: error["row"]),
        "error_count": len(errors),
        "warnings": warnings,
        "months": months,
        "can_confirm": not errors,
        "preview_token": fingerprint.hexdigest() if not errors else None,
        **counts,
    }, plan


def _upload_kind(query_kind: str | None, form_kind: str | None) -> str:
    if query_kind is not None and form_kind is not None and query_kind != form_kind:
        raise HTTPException(400, "쿼리와 파일 양식의 데이터 종류가 서로 다릅니다.")
    kind = form_kind if form_kind is not None else query_kind
    if kind is None:
        return "financial_monthly"
    if kind not in KIND_MODELS:
        raise HTTPException(400, f"지원하지 않는 데이터 종류입니다: {kind}")
    return kind


@router.post("/upload/preview")
def upload_preview(file: UploadFile = File(...), data_kind: str | None = None,
                   result_format: Annotated[Literal["json", "xlsx"], Query(alias="format")] = "json",
                   form_kind: str | None = Form(None, alias="data_kind"),
                   pdf_values: str | None = Form(None, max_length=1024),
                   user: User = Depends(require_write), db: Session = Depends(get_db)):
    """저장 전에 등록 대상을 검증하고 요청 시 오류 목록을 Excel로 반환한다."""
    kind = _upload_kind(data_kind, form_kind)
    df, digest, pdf = _read_upload(file, kind, pdf_values)
    preview, _ = _inspect_upload(db, user.company_id, kind, df, digest)
    if result_format == "xlsx":
        if pdf and pdf["blocked_reason"]:
            raise HTTPException(400, pdf["blocked_reason"])
        if not preview["errors"]:
            raise HTTPException(400, "내려받을 업로드 오류가 없습니다.")
        headings = ["원본 쪽" if pdf else "원본 행", "기준 월", "대상", "항목", "오류 이유"]
        rows = (
            (item["row"], item["month"], item["name"], TEMPLATE_HEADERS.get(issue["field"], issue["field"]), issue["message"])
            for item in preview["errors"] for issue in item["fields"]
        )
        return StreamingResponse(
            financial_workbook("업로드 오류", [(label, None) for label in headings], rows,
                               column_widths={"대상": 32, "오류 이유": 68}),
            media_type=XLSX_MEDIA_TYPE,
            headers={"Content-Disposition": "attachment; filename=dayribbon_upload_errors.xlsx",
                     "Cache-Control": "private, no-store"},
        )
    if pdf is not None:
        preview["pdf"] = pdf
        if pdf["blocked_reason"]:
            preview.update(can_confirm=False, preview_token=None)
    return {"filename": file.filename, "data_kind": kind, "data_kind_label": KIND_LABEL[kind], **preview}


@router.post("/upload")
def upload(file: UploadFile = File(...), data_kind: str | None = None,
           form_kind: str | None = Form(None, alias="data_kind"),
           preview_token: str | None = Form(None),
           pdf_values: str | None = Form(None, max_length=1024),
           user: User = Depends(require_write), db: Session = Depends(get_db)):
    kind = _upload_kind(data_kind, form_kind)
    rec = UploadRecord(company_id=user.company_id, filename=(file.filename or "upload")[:300],
                       file_type=(file.filename or "").rsplit(".", 1)[-1][:20],
                       data_kind=kind, status="검증 중", uploaded_by=user.name)
    try:
        df, digest, pdf = _read_upload(file, kind, pdf_values)
        if pdf is not None:
            if pdf["blocked_reason"]:
                raise HTTPException(400, pdf["blocked_reason"])
            if not preview_token:
                raise HTTPException(400, "PDF에서 추출한 금액은 미리보기에서 검증한 뒤 등록하세요.")
        _lock_registrations(db, user.company_id)
        summary, plan = _inspect_upload(db, user.company_id, kind, df, digest, for_update=True)
        rec.row_count = summary["row_count"]
        if summary["error_count"]:
            rec.error_count = summary["error_count"]
            first = summary["errors"][0]
            reason = first["fields"][0]
            label = TEMPLATE_HEADERS.get(reason["field"], reason["field"])
            location = f"PDF {first['row']}쪽" if pdf is not None else f"{first['row']}행"
            raise HTTPException(400, f"오류 {rec.error_count}행 중 첫 오류는 {location} {label}입니다. {reason['message']}")
        if preview_token is not None and preview_token != summary["preview_token"]:
            raise HTTPException(409, "미리보기에서 검증한 파일이나 등록 대상이 달라졌습니다. 다시 미리보기로 확인하세요.")
    except HTTPException as exc:
        rec.status, rec.error = "오류", str(exc.detail)
        db.add(rec)
        db.flush()
        audit(db, user, "DATA_UPLOAD_FAIL", "upload", rec.id, rec.error)
        db.commit()
        raise

    model = KIND_MODELS[kind]
    registered_at = utcnow()
    changed_rows = []
    for existing, values, action in plan:
        if action == "unchanged":
            continue
        before = _data_values(kind, existing) if existing else None
        if existing is None:
            existing = model(company_id=user.company_id, **values)
            db.add(existing)
        else:
            for field, value in values.items():
                setattr(existing, field, value)
        existing.registered_at, existing.registration_method = registered_at, "upload"
        changed_rows.append((existing, before))

    rec.inserted_count, rec.updated_count = summary["inserted"], summary["updated"]
    rec.unchanged_count, rec.error_count = summary["unchanged"], 0
    rec.warnings = " | ".join(summary["warnings"])
    rec.status = "완료"
    db.add(rec)
    db.flush()
    for row, before in changed_rows:
        _record_change(db, user, kind, row, before, upload_id=rec.id)
    audit(db, user, "DATA_UPLOAD", "upload", rec.id,
          f"{rec.filename} ({kind}) {rec.row_count}행 — 신규 {rec.inserted_count}, 갱신 {rec.updated_count}")

    pipeline = None
    if kind == "financial_monthly" and (rec.inserted_count or rec.updated_count):
        from ..services.analysis_engine import run_pipeline
        pipeline = run_pipeline(db, user.company_id, trigger="upload")
    db.commit()
    return {"upload_id": rec.id, "status": rec.status, "row_count": rec.row_count,
            "inserted": rec.inserted_count, "updated": rec.updated_count, "unchanged": rec.unchanged_count,
            "warnings": summary["warnings"], "months": summary["months"], "pipeline": pipeline}

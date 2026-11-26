"""기업 내부 데이터 관리 — 월별 재무 조회/수정 + Excel/CSV 업로드"""
import hashlib
import io
import json
import math
import re
from datetime import date

import pandas as pd
from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from sqlalchemy import String, func, update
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

KIND_SCHEMA = {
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
    schema = KIND_SCHEMA.get(kind) or MonthlyFinancialIn
    identity = {"month", KIND_UNIQ.get(kind)}
    return {field: getattr(row, field) for field in schema.model_fields if field not in identity}


def _record_change(db: Session, user: User, kind: str, row, before: dict | None, *,
                   deleted: bool = False, upload_id: int | None = None) -> None:
    after = {} if deleted else _data_values(kind, row)
    original = before or {}
    fields = {field: {"before": original.get(field), "after": after.get(field)}
              for field in dict.fromkeys([*original, *after]) if original.get(field) != after.get(field)}
    if fields:
        identity = KIND_UNIQ.get(kind)
        db.add(InternalDataChange(
            company_id=user.company_id, month=row.month, data_kind=kind,
            name=getattr(row, identity) if identity else "",
            action="deleted" if deleted else "updated" if before is not None else "created",
            method="upload" if upload_id is not None else "manual",
            fields=fields, changed_by=user.name, upload_id=upload_id,
        ))


@router.get("/changes")
def list_changes(month: str, before_id: int | None = None,
                 user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    _validate_month(month)
    query = db.query(InternalDataChange, UploadRecord.filename).outerjoin(
        UploadRecord, (UploadRecord.id == InternalDataChange.upload_id)
        & (UploadRecord.company_id == InternalDataChange.company_id)
    ).filter(InternalDataChange.company_id == user.company_id, InternalDataChange.month == month)
    if before_id is not None:
        query = query.filter(InternalDataChange.id < before_id)
    rows = query.order_by(InternalDataChange.id.desc()).limit(51).all()
    return {
        "items": [
            {"id": row.id, "data_kind": row.data_kind, "name": row.name, "action": row.action,
             "method": row.method, "fields": row.fields, "changed_by": row.changed_by,
             "created_at": row.created_at.isoformat() + "Z", "filename": filename}
            for row, filename in rows[:50]
        ],
        "next_before_id": rows[49][0].id if len(rows) > 50 else None,
    }


def _customer_reconciliation(db: Session, company_id: int, month: str) -> dict:
    financial = db.query(FinancialMonthly).filter_by(company_id=company_id, month=month).limit(2).all()
    customer_total = db.query(func.sum(CustomerMonthly.revenue)).filter(
        CustomerMonthly.company_id == company_id, CustomerMonthly.month == month).scalar()
    monthly_total = round(financial[0].revenue) if len(financial) == 1 else None
    customer_total = round(customer_total) if customer_total is not None else None
    complete = len(financial) == 1 and financial[0].customer_revenue_complete
    difference = monthly_total - customer_total if monthly_total is not None and customer_total is not None else None
    if len(financial) > 1:
        status = "ambiguous"
    elif difference is None:
        status = "missing"
    elif not complete:
        status = "unconfirmed"
    else:
        status = "matched" if difference == 0 else "mismatch"
    return {"monthly_total": monthly_total, "customer_total": customer_total, "difference": difference,
            "complete": complete, "can_confirm": difference is not None, "status": status}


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


@router.get("/summary")
def month_summary(month: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    _validate_month(month)
    result = {}
    for kind, model in KIND_MODELS.items():
        query = db.query(model).filter(model.company_id == user.company_id, model.month == month)
        count = query.count()
        latest = query.filter(model.registered_at.is_not(None)).order_by(
            model.registered_at.desc(), model.id.desc()).first()
        name = KIND_UNIQ.get(kind)
        invalid = query.filter(func.lower(func.trim(getattr(model, name))).in_(("", "nan"))).count() if name else 0
        if kind == "financial_monthly":
            invalid = max(0, count - 1)
        result[kind] = {"count": count, "needs_review": bool(invalid), **(_registration(latest) if latest else {})}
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
def upsert_monthly(body: MonthlyFinancialIn, user: User = Depends(require_write),
                   db: Session = Depends(get_db)):
    _validate_month(body.month)
    if not all(math.isfinite(v) for v in body.model_dump(exclude={"month"}).values()):
        raise HTTPException(400, "금액과 환율에는 유한한 숫자를 입력하세요.")
    _lock_registrations(db, user.company_id)
    row = db.query(FinancialMonthly).filter(
        FinancialMonthly.company_id == user.company_id,
        FinancialMonthly.month == body.month).with_for_update().first()
    before = _data_values("financial_monthly", row) if row else None
    if row:
        for k, v in body.model_dump(exclude={"month"}).items():
            setattr(row, k, v)
        action = "FINANCIAL_UPDATE"
    else:
        row = FinancialMonthly(company_id=user.company_id, **body.model_dump())
        db.add(row)
        action = "FINANCIAL_CREATE"
    row.registered_at, row.registration_method = utcnow(), "manual"
    audit(db, user, action, "financial_monthly", body.month,
          f"매출 {body.revenue:,.0f}원")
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
                 user: User = Depends(get_current_user),
                 db: Session = Depends(get_db)):
    """제품별/거래처별/원자재 데이터 목록 조회"""
    model = KIND_MODELS.get(data_kind)
    if not model or data_kind == "financial_monthly":
        raise HTTPException(400, f"지원하지 않는 데이터 종류입니다: {data_kind}")
    q = db.query(model).filter(model.company_id == user.company_id)
    if month is not None:
        _validate_month(month)
        q = q.filter(model.month == month)
    rows = q.order_by(model.month.desc(), model.id).limit(200).all()
    return [
        {**{c.name: getattr(r, c.name) for c in model.__table__.columns
            if c.name not in ("company_id", "registered_at", "registration_method")}, **_registration(r)}
        for r in rows
    ]


@router.post("/records/{data_kind}")
def upsert_record(data_kind: str, body: dict,
                  user: User = Depends(require_write),
                  db: Session = Depends(get_db)):
    """제품별/거래처별/원자재 데이터 단건 등록·수정 (month + 명칭 기준 upsert)"""
    model = KIND_MODELS.get(data_kind)
    schema = KIND_SCHEMA.get(data_kind)
    uniq = KIND_UNIQ.get(data_kind)
    if not model or not schema:
        raise HTTPException(400, f"지원하지 않는 데이터 종류입니다: {data_kind}")
    try:
        data = schema(**body)
    except Exception as e:
        raise HTTPException(400, f"입력 형식 오류: {e}")
    month = data.month
    _validate_month(month)
    values = data.model_dump()
    name_val = values[uniq] = values[uniq].strip()
    if not name_val or len(name_val) > 200:
        raise HTTPException(400, "명칭은 1자 이상 200자 이하로 입력하세요.")
    for field, value in values.items():
        column = model.__table__.columns[field]
        if (isinstance(value, float) and not math.isfinite(value)) or (
            isinstance(value, str) and len(value) > column.type.length
        ):
            raise HTTPException(400, f"{field} 값이 허용 범위를 벗어났습니다.")
    _lock_registrations(db, user.company_id)
    row = db.query(model).filter(
        model.company_id == user.company_id,
        model.month == month,
        getattr(model, uniq) == name_val).with_for_update().first()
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


@router.get("/uploads")
def list_uploads(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    rows = (
        db.query(UploadRecord)
        .filter(UploadRecord.company_id == user.company_id)
        .order_by(UploadRecord.created_at.desc()).limit(50).all()
    )
    return [
        {"id": u.id, "filename": u.filename, "file_type": u.file_type,
         "data_kind": u.data_kind, "data_kind_label": KIND_LABEL.get(u.data_kind, u.data_kind),
         "status": u.status, "row_count": u.row_count, "warnings": u.warnings,
         "inserted": u.inserted_count, "updated": u.updated_count,
         "unchanged": u.unchanged_count, "error_count": u.error_count,
         "error": u.error, "uploaded_by": u.uploaded_by,
         "created_at": u.created_at.isoformat() + "Z" if u.created_at else ""}
        for u in rows
    ]


@router.get("/template")
def download_template(data_kind: str = "financial_monthly"):
    if data_kind not in KIND_MODELS:
        raise HTTPException(400, "지원하지 않는 데이터 종류입니다.")
    fields = (KIND_SCHEMA.get(data_kind) or MonthlyFinancialIn).model_fields
    required = _required_cols(data_kind)
    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl") as w:
        pd.DataFrame(columns=[TEMPLATE_HEADERS[field] for field in fields]).to_excel(w, index=False, sheet_name="데이터 입력")
        guide = [{"컬럼명": TEMPLATE_HEADERS[field], "기존 영문명": field,
                  "필수": "예" if field in required else "선택", "입력 기준": TEMPLATE_GUIDE.get(field, "")}
                 for field in fields]
        pd.DataFrame(guide).to_excel(w, index=False, sheet_name="입력 안내")
        if data_kind == "financial_monthly":
            TEMPLATE.rename(columns=TEMPLATE_HEADERS).to_excel(w, index=False, sheet_name="데모 입력 예시")
    buf.seek(0)
    return StreamingResponse(
        buf, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": "attachment; filename=dayribbon_upload_template.xlsx"})


MAX_UPLOAD_BYTES = 20 * 1024 * 1024  # 20MB


def _read_upload(file: UploadFile) -> pd.DataFrame:
    name = (file.filename or "").lower()
    content = file.file.read(MAX_UPLOAD_BYTES + 1)
    if len(content) > MAX_UPLOAD_BYTES:
        raise HTTPException(413, f"파일 크기가 {MAX_UPLOAD_BYTES // (1024*1024)}MB를 초과합니다.")
    if name.endswith(".csv"):
        for enc in ("utf-8-sig", "cp949", "utf-8"):
            try:
                return pd.read_csv(io.BytesIO(content), encoding=enc, dtype=object,
                                   keep_default_na=False, skip_blank_lines=False)
            except Exception:
                continue
        raise HTTPException(400, "CSV 파일을 읽을 수 없습니다. 인코딩(UTF-8/CP949)을 확인하세요.")
    if name.endswith((".xlsx", ".xls")):
        try:
            return pd.read_excel(io.BytesIO(content), dtype=object, keep_default_na=False)
        except Exception as e:
            raise HTTPException(400, f"Excel 파일을 읽을 수 없습니다: {e}")
    raise HTTPException(400, "지원하지 않는 파일 형식입니다. .csv 또는 .xlsx 파일을 업로드하세요.")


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
    required = {"month"}
    if data_kind == "financial_monthly":
        required |= {"revenue", "operating_profit"}
    elif data_kind == "product_monthly":
        required |= {"product_name", "revenue", "cost"}
    elif data_kind == "customer_monthly":
        required |= {"customer_name", "revenue"}
    elif data_kind == "material_purchase":
        required |= {"material_name", "amount_krw"}
    return required


def _prepare_df(df: pd.DataFrame, data_kind: str) -> tuple[list, list, list]:
    """파일의 행을 검증하고 등록에 사용할 필드만 반환한다."""
    model = KIND_MODELS[data_kind]
    field_names = list((KIND_SCHEMA.get(data_kind) or MonthlyFinancialIn).model_fields)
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
    key_fields = ["month", KIND_UNIQ[data_kind]] if data_kind in KIND_UNIQ else ["month"]

    for row_number, cells in enumerate(df[columns].itertuples(index=False, name=None), 2):
        values, problems = {}, []
        for field, raw in zip(columns, cells):
            column = model.__table__.columns[field]
            value = "" if pd.isna(raw) else str(raw).strip()
            if not value:
                if field in required:
                    problems.append({"field": field, "message": "필수값이 비어 있습니다."})
                continue
            if field == "month":
                if isinstance(raw, date):
                    value = f"{raw.year:04d}-{raw.month:02d}"
                if not MONTH_PATTERN.fullmatch(value):
                    problems.append({"field": field, "message": "YYYY-MM 형식의 유효한 연월을 입력하세요."})
                    continue
            if isinstance(column.type, String):
                if len(value) > column.type.length:
                    problems.append({"field": field, "message": f"{column.type.length}자 이내로 입력하세요."})
                    continue
            else:
                try:
                    if re.fullmatch(r"[+-]?[0-9]{1,3}(,[0-9]{3})+(\.[0-9]+)?", value):
                        value = value.replace(",", "")
                    value = float(value)
                    if not math.isfinite(value):
                        raise ValueError
                except ValueError:
                    problems.append({"field": field, "message": "유한한 숫자를 입력하세요."})
                    continue
            values[field] = value
        if problems:
            errors.append({"row": row_number, "fields": problems})
            continue

        key = tuple(values[field] for field in key_fields)
        if key in seen:
            first_number, first_values = seen[key]
            if first_values == values:
                duplicates += 1
            else:
                errors.append({"row": row_number, "fields": [{
                    "field": key_fields[-1], "message": f"{first_number}행과 식별값이 같지만 내용이 다릅니다.",
                }]})
            continue
        seen[key] = (row_number, values)
        parsed.append((row_number, values))

    if duplicates:
        warnings.append(f"내용이 같은 중복 행 {duplicates}건을 제외했습니다.")
    return parsed, errors, warnings


def _inspect_upload(db: Session, company_id: int, kind: str, df: pd.DataFrame,
                    *, for_update: bool = False) -> tuple[dict, list]:
    parsed, errors, warnings = _prepare_df(df, kind)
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
            key = (row.month, getattr(row, name)) if name else (row.month,)
            if key in current:
                ambiguous.add(key)
            current.setdefault(key, row)

    changes, plan = [], []
    counts = {"inserted": 0, "updated": 0, "unchanged": 0}
    fingerprint = hashlib.sha256(json.dumps([company_id, kind]).encode("utf-8"))
    for row_number, values in parsed:
        month = values["month"]
        key = (month, values[name]) if name else (month,)
        if key in ambiguous:
            errors.append({"row": row_number, "fields": [{
                "field": name or "month", "message": "기존 데이터에 같은 식별값이 여러 건 있습니다.",
            }]})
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
        fingerprint.update(json.dumps(
            [row_number, existing.id if existing else None, before, values],
            ensure_ascii=False, sort_keys=True).encode("utf-8"))
        if action == "updated" and len(changes) < 50:
            changes.append({"row": row_number, "month": month, "name": values.get(name), "fields": changed})

    return {
        "row_count": len(plan) + len(errors),
        "columns": list(dict.fromkeys(field for _, values in parsed for field in values)),
        "preview": [values for _, values in parsed[:10]],
        "changes": changes,
        "errors": sorted(errors, key=lambda error: error["row"])[:50],
        "error_count": len(errors),
        "warnings": warnings,
        "months": months,
        "can_confirm": not errors,
        "preview_token": fingerprint.hexdigest() if not errors else None,
        **counts,
    }, plan


@router.post("/upload/preview")
def upload_preview(file: UploadFile = File(...), data_kind: str | None = None,
                   form_kind: str | None = Form(None, alias="data_kind"),
                   user: User = Depends(require_write), db: Session = Depends(get_db)):
    """등록할 행과 기존 값의 변경 내용을 저장 전에 표시한다."""
    kind = data_kind or form_kind or "financial_monthly"
    if kind not in KIND_MODELS:
        raise HTTPException(400, f"지원하지 않는 데이터 종류입니다: {kind}")
    preview, _ = _inspect_upload(db, user.company_id, kind, _read_upload(file))
    return {"filename": file.filename, "data_kind": kind, "data_kind_label": KIND_LABEL[kind], **preview}


@router.post("/upload")
def upload(file: UploadFile = File(...), data_kind: str | None = None,
           form_kind: str | None = Form(None, alias="data_kind"),
           preview_token: str | None = Form(None),
           user: User = Depends(require_write), db: Session = Depends(get_db)):
    kind = data_kind or form_kind or "financial_monthly"
    if kind not in KIND_MODELS:
        raise HTTPException(400, f"지원하지 않는 데이터 종류입니다: {kind}")
    rec = UploadRecord(company_id=user.company_id, filename=(file.filename or "upload")[:300],
                       file_type=(file.filename or "").rsplit(".", 1)[-1][:20],
                       data_kind=kind, status="검증 중", uploaded_by=user.name)
    try:
        df = _read_upload(file)
        _lock_registrations(db, user.company_id)
        summary, plan = _inspect_upload(db, user.company_id, kind, df, for_update=True)
        rec.row_count = summary["row_count"]
        if summary["error_count"]:
            rec.error_count = summary["error_count"]
            first = summary["errors"][0]
            reason = first["fields"][0]
            raise HTTPException(400, f"오류 {rec.error_count}행: {first['row']}행 {reason['field']} — {reason['message']}")
        if preview_token is not None and preview_token != summary["preview_token"]:
            raise HTTPException(409, "미리보기 이후 데이터가 변경되었습니다. 다시 미리보기로 확인하세요.")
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

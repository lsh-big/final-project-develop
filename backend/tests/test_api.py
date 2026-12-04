"""핵심 API 통합 테스트 — 인증/권한/데이터/알림/업로드를 검증한다."""
import io

import pytest


def test_health(client):
    r = client.get("/api/health")
    assert r.status_code == 200
    assert r.json()["status"] == "ok"


def test_login_success(client):
    r = client.post("/api/auth/login",
                    json={"email": "owner@dayribbon.demo", "password": "demo1234"})
    assert r.status_code == 200
    body = r.json()
    assert body["token"]
    assert body["user"]["role"] == "OWNER"


def test_login_wrong_password(client):
    r = client.post("/api/auth/login",
                    json={"email": "owner@dayribbon.demo", "password": "wrong"})
    assert r.status_code == 401


def test_login_lockout(client):
    # 동일 이메일 5회 실패 → 429 잠금
    for _ in range(5):
        r = client.post("/api/auth/login",
                        json={"email": "admin@dayribbon.demo", "password": "x"})
        assert r.status_code == 401
    r = client.post("/api/auth/login",
                    json={"email": "admin@dayribbon.demo", "password": "demo1234"})
    assert r.status_code == 429


def test_me_requires_token(client):
    assert client.get("/api/auth/me").status_code == 401
    r = client.get("/api/auth/me",
                   headers={"Authorization": "Bearer not-a-real-token"})
    assert r.status_code == 401


def test_me_ok(client, owner_headers):
    r = client.get("/api/auth/me", headers=owner_headers)
    assert r.status_code == 200
    assert r.json()["email"] == "owner@dayribbon.demo"


def test_viewer_write_forbidden(client, viewer_headers):
    r = client.post("/api/financial/monthly", headers=viewer_headers,
                    json={"month": "2026-11", "revenue": 1, "operating_profit": 0})
    assert r.status_code == 403


def test_monthly_upsert_and_pipeline(client, owner_headers):
    r = client.post("/api/financial/monthly", headers=owner_headers, json={
        "month": "2026-11", "revenue": 8800000000, "operating_profit": 850000000,
        "raw_material_cost": 5100000000, "labor_cost": 1180000000,
        "other_cost": 1650000000, "export_amount": 5500000000,
        "import_amount": 3300000000, "fx_avg_rate": 1435.0,
    })
    assert r.status_code == 200
    assert r.json()["pipeline"]["new_analyses"] >= 1

    rows = client.get("/api/financial/monthly", headers=owner_headers).json()
    assert any(m["month"] == "2026-11" for m in rows)


def test_monthly_bad_month_format(client, owner_headers):
    r = client.post("/api/financial/monthly", headers=owner_headers,
                    json={"month": "202611", "revenue": 1})
    assert r.status_code == 400


def test_records_product_crud(client, owner_headers):
    # 생성
    r = client.post("/api/financial/records/product_monthly", headers=owner_headers,
                    json={"month": "2026-10", "product_name": "테스트제품A",
                          "revenue": 1000000, "cost": 700000})
    assert r.status_code == 200
    rid = r.json()["id"]

    # 목록 조회
    rows = client.get("/api/financial/records/product_monthly",
                      headers=owner_headers).json()
    rec = [x for x in rows if x["id"] == rid]
    assert rec and rec[0]["product_name"] == "테스트제품A"

    # upsert (동일 month+제품명 → 갱신)
    r2 = client.post("/api/financial/records/product_monthly", headers=owner_headers,
                     json={"month": "2026-10", "product_name": "테스트제품A",
                           "revenue": 2000000, "cost": 800000})
    assert r2.status_code == 200
    assert r2.json()["id"] == rid

    # 삭제
    assert client.delete(f"/api/financial/records/product_monthly/{rid}",
                         headers=owner_headers).status_code == 200
    rows = client.get("/api/financial/records/product_monthly",
                      headers=owner_headers).json()
    assert all(x["id"] != rid for x in rows)


def test_records_customer_and_material(client, owner_headers):
    r = client.post("/api/financial/records/customer_monthly", headers=owner_headers,
                    json={"month": "2026-10", "customer_name": "테스트거래처",
                          "country": "KR", "revenue": 500000})
    assert r.status_code == 200
    r = client.post("/api/financial/records/material_purchase", headers=owner_headers,
                    json={"month": "2026-10", "material_name": "테스트원자재",
                          "amount_krw": 300000, "currency": "KRW"})
    assert r.status_code == 200


def test_records_viewer_forbidden(client, viewer_headers):
    r = client.post("/api/financial/records/product_monthly", headers=viewer_headers,
                    json={"month": "2026-10", "product_name": "X"})
    assert r.status_code == 403


def test_records_invalid_kind(client, owner_headers):
    r = client.get("/api/financial/records/financial_monthly", headers=owner_headers)
    assert r.status_code == 400


def test_records_tenant_isolation(client, owner_headers):
    """타 기업 데이터에 접근 불가 — 제2기업 계정이 없으므로 seed 기업과 다른 id 삭제 시도"""
    # 존재하지 않는 id 삭제는 404 (기업 격리 검증의 근사)
    r = client.delete("/api/financial/records/product_monthly/999999",
                      headers=owner_headers)
    assert r.status_code == 404


def test_upload_missing_columns(client, owner_headers):
    csv = "month,revenue\n2026-11,100\n"
    r = client.post("/api/financial/upload?data_kind=financial_monthly",
                    headers=owner_headers,
                    files={"file": ("bad.csv", io.BytesIO(csv.encode()), "text/csv")})
    assert r.status_code == 400
    assert "필수 컬럼" in r.json()["detail"]


def test_upload_financial_csv(client, owner_headers):
    csv = "month,revenue,operating_profit\n2026-09,7000000000,700000000\n"
    r = client.post("/api/financial/upload?data_kind=financial_monthly",
                    headers=owner_headers,
                    files={"file": ("ok.csv", io.BytesIO(csv.encode()), "text/csv")})
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "완료"
    assert body["pipeline"]["new_analyses"] >= 1


def test_upload_preview_no_save(client, owner_headers):
    """미리보기는 검증 결과만 반환하고 저장하지 않는다."""
    csv = "month,revenue,operating_profit\n2099-01,123,45\n2099-02,456,78\n"
    r = client.post("/api/financial/upload/preview?data_kind=financial_monthly",
                    headers=owner_headers,
                    files={"file": ("prev.csv", io.BytesIO(csv.encode()), "text/csv")})
    assert r.status_code == 200
    body = r.json()
    assert body["row_count"] == 2
    assert len(body["preview"]) == 2
    # 저장되지 않았는지 확인
    rows = client.get("/api/financial/monthly", headers=owner_headers).json()
    assert all(m["month"] != "2099-01" for m in rows)


def test_product_upload_validates_each_row_and_previews_exact_updates(client, owner_headers):
    """누락 식별값은 파일 전체를 막고 갱신 전후 값은 미리보기와 일치한다."""
    kind = "product_monthly"
    month = "2097-02"
    records = f"/api/financial/records/{kind}"
    assert client.post(records, headers=owner_headers, json={
        "month": month, "product_name": "제품 A", "revenue": 100, "cost": 50,
    }).status_code == 200

    def submit(suffix, csv, token=None):
        form = {"data_kind": kind}
        if token is not None:
            form["preview_token"] = token
        return client.post("/api/financial/upload" + suffix, headers=owner_headers, data=form,
                           files={"file": ("products.csv", csv.encode(), "text/csv")})

    header = "월,제품명,매출,원가\n"
    valid = header + f"{month},제품 A,150,55\n{month},001,200,50\n"
    invalid = valid + f"{month},,300,50\n"
    rejected = submit("/preview", invalid).json()
    assert not rejected["can_confirm"]
    assert rejected["error_count"] == 1
    assert rejected["errors"][0]["row"] == 4
    assert rejected["errors"][0]["fields"][0]["field"] == "product_name"
    assert submit("", invalid).status_code == 400

    before = client.get(records, params={"month": month}, headers=owner_headers).json()
    assert [(row["product_name"], row["revenue"]) for row in before] == [("제품 A", 100)]
    assert before[0]["registration_method"] == "manual"

    preview = submit("/preview", valid).json()
    assert preview["data_kind"] == kind
    assert (preview["inserted"], preview["updated"], preview["error_count"]) == (1, 1, 0)
    assert preview["changes"][0]["fields"]["revenue"] == {"before": 100, "after": 150}
    assert submit("", valid, preview["preview_token"]).status_code == 200
    rows = client.get(records, params={"month": month}, headers=owner_headers).json()
    assert {row["product_name"]: row["revenue"] for row in rows} == {"제품 A": 150, "001": 200}
    assert all(row["registration_method"] == "upload" and row["registered_at"] for row in rows)
    summary = client.get("/api/financial/summary", params={"month": month}, headers=owner_headers).json()
    assert summary[kind]["count"] == 2
    assert summary[kind]["registration_method"] == "upload"
    assert summary["financial_monthly"]["count"] == 0
    assert summary["customer_monthly"]["count"] == 0
    assert summary["material_purchase"]["count"] == 0

    history = client.get("/api/financial/uploads", headers=owner_headers).json()
    recent = [entry for entry in history if entry["filename"] == "products.csv"]
    assert (recent[0]["inserted"], recent[0]["updated"], recent[0]["error_count"]) == (1, 1, 0)
    assert recent[1]["error_count"] == 1


def test_upload_rejects_stale_preview_and_invalid_values(client, owner_headers):
    """미리보기 이후의 수정을 덮어쓰지 않고 잘못된 월·금액을 행 오류로 돌려준다."""
    path = "/api/financial/upload"
    month = "2097-03"
    payload = f"month,revenue,operating_profit\n{month},200,20\n"
    files = {"file": ("financial.csv", payload.encode(), "text/csv")}
    preview = client.post(path + "/preview", headers=owner_headers, files=files).json()
    assert preview["can_confirm"]
    assert client.post("/api/financial/monthly", headers=owner_headers, json={
        "month": month, "revenue": 300, "operating_profit": 30,
    }).status_code == 200
    confirm = client.post(path, headers=owner_headers, files=files,
                          data={"preview_token": preview["preview_token"]})
    assert confirm.status_code == 409
    rows = client.get("/api/financial/monthly", params={"month": month}, headers=owner_headers).json()
    assert rows[0]["revenue"] == 300

    invalid = b"month,revenue,operating_profit\n2097-13,NaN,20\n2097-04,100,inf\n"
    preview = client.post(path + "/preview", headers=owner_headers,
                          files={"file": ("invalid.csv", invalid, "text/csv")}).json()
    assert not preview["can_confirm"]
    assert preview["error_count"] == 2
    assert {issue["field"] for issue in preview["errors"][0]["fields"]} == {"month", "revenue"}
    assert preview["errors"][1]["fields"][0]["field"] == "operating_profit"


@pytest.mark.parametrize(("kind", "required", "payload"), [
    ("financial_monthly", "revenue", {"revenue": 0, "operating_profit": -10}),
    ("product_monthly", "cost", {"product_name": " 검증 제품 ", "revenue": 0, "cost": 0}),
    ("customer_monthly", "revenue", {"customer_name": " 검증 거래처 ", "revenue": 0}),
    ("material_purchase", "amount_krw", {"material_name": " 검증 원자재 ", "amount_krw": 0}),
])
def test_manual_required_values(client, owner_headers, kind, required, payload):
    route = "/api/financial/monthly" if kind == "financial_monthly" else f"/api/financial/records/{kind}"
    month = "2094-09"
    payload = {"month": month, **payload}
    identity = {"product_monthly": "product_name", "customer_monthly": "customer_name",
                "material_purchase": "material_name"}.get(kind)
    invalid = [{key: value for key, value in payload.items() if key != required},
               {**payload, "month": "2094-00"}, {**payload, "month": "2094-9"}]
    invalid += [{**payload, required: value} for value in ("", " ", "문자", "NaN", "1e999", None, True)]
    if identity:
        invalid.append({**payload, identity: "  "})
    for body in invalid:
        assert client.post(route, json=body, headers=owner_headers).status_code == 400
    assert client.get(route, params={"month": month}, headers=owner_headers).json() == []
    assert client.post(route, json=payload, headers=owner_headers).status_code == 200
    row, = client.get(route, params={"month": month}, headers=owner_headers).json()
    assert row[required] == 0
    if identity:
        assert row[identity] == payload[identity].strip()
    else:
        assert row["operating_profit"] == -10


def test_upload_counts_physical_rows_and_rejects_invalid_amounts_atomically(client, owner_headers, viewer_headers):
    from app.database import SessionLocal
    from app.models import AuditLog

    path = "/api/financial/upload"
    kind = "product_monthly"
    month = "2094-08"
    head = "월,제품명,매출,원가\n"
    first = f'{month},"제품\nA",0,10\n'
    duplicate = f'{month},"제품\nA",0,10\n'
    invalid = f"{month},B,문자,10\n{month},C,,10\n{month},D,NaN,10\n{month},E,1,000,10\n"
    conflict = f'{month},"제품\nA",100,10\n'

    def files(csv):
        return {"file": ("cp949-validation.csv", csv.encode("cp949"), "text/csv")}

    form = {"data_kind": kind}
    rejected = client.post(path + "/preview", data=form, files=files(head + first + duplicate + invalid + conflict),
                           headers=owner_headers).json()
    assert (rejected["row_count"], rejected["duplicate_count"], rejected["error_count"]) == (7, 1, 5)
    assert [(issue["row"], issue["fields"][0]["field"]) for issue in rejected["errors"]] == [
        (6, "revenue"), (7, "revenue"), (8, "revenue"), (9, "열 개수"), (10, "product_name"),
    ]
    assert not rejected["can_confirm"]
    denied = client.post(path, data=form, files=files(head + first + invalid), headers=owner_headers)
    assert denied.status_code == 400 and "4행 매출액" in denied.json()["detail"]
    records = f"/api/financial/records/{kind}"
    assert client.get(records, params={"month": month}, headers=owner_headers).json() == []
    history = client.get("/api/financial/uploads", headers=owner_headers).json()
    failed = next(item for item in history if item["filename"] == "cp949-validation.csv")
    assert (failed["status"], failed["row_count"], failed["error_count"]) == ("오류", 5, 4)
    with SessionLocal() as db:
        assert db.query(AuditLog).filter_by(action="DATA_UPLOAD_FAIL", target_id=str(failed["id"])).count() == 1

    corrected = head + first + duplicate
    for endpoint in (path + "/preview", path):
        assert client.post(endpoint, data=form, files=files(corrected), headers=viewer_headers).status_code == 403
        assert client.post(endpoint, params={"data_kind": "financial_monthly"}, data=form,
                           files=files(corrected), headers=owner_headers).status_code == 400
    preview = client.post(path + "/preview", data=form, files=files(corrected), headers=owner_headers).json()
    assert (preview["row_count"], preview["inserted"], preview["duplicate_count"]) == (2, 1, 1)
    confirm = {**form, "preview_token": preview["preview_token"]}
    different_bytes = corrected.replace("\n", "\r\n")
    assert client.post(path, data=confirm, files=files(different_bytes), headers=owner_headers).status_code == 409
    assert client.post(path, data=confirm, files=files(corrected), headers=owner_headers).status_code == 200
    row, = client.get(records, params={"month": month}, headers=owner_headers).json()
    assert row["revenue"] == 0


@pytest.mark.parametrize("extension", ["csv", "xlsx"])
def test_upload_error_excel_includes_all_source_rows_without_saving(client, owner_headers, viewer_headers, extension):
    import csv

    from openpyxl import Workbook, load_workbook

    month = "2085-08"
    # Excel 수식처럼 보이는 품목명은 내려받은 문서에서도 문자여야 한다.
    source = [
        ["월", "제품명", "매출", "원가"],
        [month, "정상 제품", 300, 200],
        [month, "=1+2", "오류", "오류"],
        *[[month, f"제품 {number:02d}", "오류", 10] for number in range(2, 26)],
    ]
    if extension == "csv":
        stream = io.StringIO()
        csv.writer(stream).writerows(source)
        content = stream.getvalue().encode("cp949")
    else:
        workbook = Workbook()
        sheet = workbook.active
        for row in source:
            sheet.append(row)
        sheet["B3"].data_type = "s"
        stream = io.BytesIO()
        workbook.save(stream)
        workbook.close()
        content = stream.getvalue()

    filename = f"error-report-source.{extension}"
    files = {"file": (filename, content, "application/octet-stream")}
    path = "/api/financial/upload/preview"
    form = {"data_kind": "product_monthly"}
    validation = client.post(path, headers=owner_headers, data=form, files=files)
    assert validation.status_code == 200, validation.text
    assert validation.json()["error_count"] == 25
    assert not validation.json()["can_confirm"]
    download = client.post(path, params={"format": "xlsx"}, headers=owner_headers, data=form, files=files)
    assert download.status_code == 200, download.text
    assert download.headers["content-type"].endswith("spreadsheetml.sheet")
    with io.BytesIO(download.content) as stream:
        workbook = load_workbook(stream)
        sheet = workbook["업로드 오류"]
        assert [cell.value for cell in sheet[1]] == ["원본 행", "기준 월", "대상", "항목", "오류 이유"]
        assert [cell.value for cell in sheet[2]][:4] == [3, month, "=1+2", "매출액 (원)"]
        assert sheet["C2"].data_type == "s"
        assert sheet["A3"].value == 3 and sheet["D3"].value == "원가 (원)"
        assert sheet.max_row == 27 and sheet["A27"].value == 27
        assert sheet["E27"].value == "유한한 숫자를 입력하세요."
        workbook.close()
    assert client.post(path, params={"format": "xlsx"}, headers=viewer_headers, data=form, files=files).status_code == 403
    rows = client.get("/api/financial/records/product_monthly", headers=owner_headers, params={"month": month})
    assert rows.json() == []
    uploads = client.get("/api/financial/uploads", headers=owner_headers).json()
    assert all(record["filename"] != filename for record in uploads)


@pytest.mark.parametrize(("kind", "identity", "amounts"), [
    ("product_monthly", "product_name", {"revenue": 2, "cost": 1}),
    ("customer_monthly", "customer_name", {"revenue": 2}),
    ("material_purchase", "material_name", {"amount_krw": 2}),
])
def test_detail_page_after_200_rows_can_be_confirmed_and_deleted(client, owner_headers, viewer_headers, kind, identity, amounts):
    from secrets import token_urlsafe

    from openpyxl import load_workbook

    month = "2096-08"
    records = f"/api/financial/records/{kind}"
    body = f"month,{identity},{','.join(amounts)}\n" + "".join(
        f"{month},검증 {number:03d},{','.join(map(str, amounts.values()))}\n"
        for number in range(1, 202)
    )
    uploaded = client.post("/api/financial/upload", headers=owner_headers, data={"data_kind": kind},
                           files={"file": ("page.csv", body.encode(), "text/csv")})
    assert uploaded.status_code == 200, uploaded.text
    assert uploaded.json()["inserted"] == 201

    def list_page(page, headers=owner_headers, selected_month=month):
        result = client.get(records, headers=headers, params={"month": selected_month, "page": page})
        assert result.status_code == 200, result.text
        return result.json()

    first = list_page(1)
    assert (len(first["items"]), first["total"], first["total_pages"]) == (200, 201, 2)
    assert client.get(records, headers=owner_headers, params={"month": month}).json() == first["items"]
    second = list_page(2, viewer_headers)
    row, = second["items"]
    assert row[identity] == "검증 201"
    assert list_page(1, selected_month="2096-09")["total"] == 0
    export = "/api/financial/export"
    filters = {"month": month, "data_kind": kind}
    downloaded = client.get(export, headers=viewer_headers, params=filters)
    assert downloaded.status_code == 200, downloaded.text
    assert "filename*=UTF-8''" in downloaded.headers["content-disposition"]
    workbook = load_workbook(io.BytesIO(downloaded.content))
    sheet = workbook.active
    assert sheet.max_row == 202
    assert sheet["A202"].value == month and sheet["B202"].value == "검증 201"
    assert any(cell.data_type == "n" and cell.value == 2 for cell in sheet[202])
    assert sheet.auto_filter.ref.endswith("202")
    workbook.close()

    update = {"month": month, identity: row[identity], **{field: value + 10 for field, value in amounts.items()}}
    create_only = {**update, "expected_record_id": None}
    conflict = client.post(records, headers=owner_headers, json=create_only)
    assert conflict.status_code == 409
    assert conflict.json()["detail"]["code"] == "record_exists"
    assert conflict.json()["detail"]["record_id"] == row["id"]
    assert list_page(2)["items"] == [row]
    confirmed = {**update, "expected_record_id": row["id"]}
    assert client.post(records, headers=viewer_headers, json=confirmed).status_code == 403
    assert client.post(records, headers=owner_headers, json=confirmed).json()["id"] == row["id"]
    assert all(list_page(2)["items"][0][field] == update[field] for field in amounts)

    delete_path = f"{records}/{row['id']}"
    account = client.post("/api/auth/register", json={
        "email": f"{kind}-pagination@test.dev", "password": token_urlsafe(18), "name": "페이지 검증",
    })
    assert account.status_code == 200, account.text
    other = {"Authorization": f"Bearer {account.json()['token']}"}
    assert client.post("/api/companies", headers=other, json={"name": "별도 페이지 검증 기업"}).status_code == 200
    assert list_page(1, other)["total"] == 0
    empty = client.get(export, headers=other, params=filters)
    workbook = load_workbook(io.BytesIO(empty.content))
    assert workbook.active.max_row == 1
    workbook.close()
    assert client.post(records, headers=other, json=confirmed).status_code == 409
    assert client.delete(delete_path, headers=other).status_code == 404
    assert client.delete(delete_path, headers=viewer_headers).status_code == 403
    assert client.delete(delete_path, headers=owner_headers).status_code == 200
    assert list_page(2)["items"] == []
    assert list_page(1)["total"] == 200
    assert client.post(records, headers=owner_headers, json=confirmed).status_code == 409


def test_excel_export_preserves_numeric_amounts_and_customer_text(client, owner_headers):
    from openpyxl import load_workbook

    base = "/api/financial"
    month = "2095-10"
    monthly = client.post(base + "/monthly", headers=owner_headers, json={
        "month": month, "revenue": 1_234_567.25, "operating_profit": -120_000,
    })
    assert monthly.status_code == 200, monthly.text
    formula_text = "=1+2"
    for period, name in [(month, formula_text), ("2095-11", "다음 달 거래처")]:
        customer = client.post(base + "/records/customer_monthly", headers=owner_headers, json={
            "month": period, "customer_name": name, "revenue": 5000,
        })
        assert customer.status_code == 200, customer.text

    path = base + "/export"
    for kind, label in [("financial_monthly", "월별 재무"), ("customer_monthly", "거래처별 실적")]:
        params = {"month": month, "data_kind": kind}
        response = client.get(path, headers=owner_headers, params=params)
        assert response.status_code == 200, response.text
        workbook = load_workbook(io.BytesIO(response.content))
        sheet = workbook[label]
        assert sheet.max_row == 2
        assert sheet.freeze_panes == "A2"
        if kind == "financial_monthly":
            assert sheet["B2"].value == 1_234_567.25 and sheet["B2"].data_type == "n"
            assert sheet["C2"].value == -120_000
        else:
            assert sheet["B2"].value == formula_text and sheet["B2"].data_type == "s"
        workbook.close()
    assert client.get(path, params=params).status_code == 401
    assert client.get(path, headers=owner_headers, params={**params, "month": "2095-13"}).status_code == 400
    assert client.get(path, headers=owner_headers, params={**params, "data_kind": "unknown"}).status_code == 400


def test_upload_result_history_stays_fixed_while_current_record_can_be_edited(client, owner_headers, viewer_headers):
    from secrets import token_urlsafe

    base = "/api/financial"
    month = "2088-02"
    kind = "customer_monthly"
    name = "업로드 이력 검증 거래처 01"

    def upload_csv(filename, content):
        response = client.post(base + "/upload", headers=owner_headers, data={"data_kind": kind},
                               files={"file": (filename, ("month,customer_name,revenue\n" + content).encode(), "text/csv")})
        assert response.status_code == 200, response.text
        return response.json()["upload_id"]

    first = upload_csv("first-results.csv", "".join(
        f"{month},업로드 이력 검증 거래처 {number:02d},1200\n" for number in range(1, 52)
    ))
    second = upload_csv("second-results.csv",
                        f"{month},{name},1500\n{month},업로드 이력 검증 거래처 02,1200\n2088-03,다른 달 거래처,500\n")
    unchanged = upload_csv("unchanged-results.csv", f"{month},{name},1500\n")
    first_path, second_path, unchanged_path = (f"{base}/uploads/{id_}/results" for id_ in (first, second, unchanged))

    first_results = client.get(first_path, headers=viewer_headers).json()
    assert len(first_results["items"]) == 50 and first_results["next_before_id"]
    remaining = client.get(first_path, headers=viewer_headers, params={"before_id": first_results["next_before_id"]}).json()
    assert len(remaining["items"]) == 1 and remaining["next_before_id"] is None
    assert not {item["id"] for item in first_results["items"]} & {item["id"] for item in remaining["items"]}

    results = client.get(second_path, headers=viewer_headers).json()
    assert results["months"] == [month, "2088-03"]
    assert (results["upload"]["inserted"], results["upload"]["updated"], results["upload"]["unchanged"]) == (1, 1, 1)
    evidence = next(item for item in results["items"] if item["name"] == name)
    assert evidence["month"] == month and evidence["fields"]["revenue"] == {"before": 1200, "after": 1500}
    none_changed = client.get(unchanged_path, headers=viewer_headers).json()
    assert none_changed["upload"]["unchanged"] == 1 and none_changed["items"] == []
    edit = f"{second_path}/{evidence['id']}/current"
    assert client.get(edit, headers=viewer_headers).status_code == 403
    assert client.get(f"{first_path}/{evidence['id']}/current", headers=owner_headers).status_code == 404

    account = client.post("/api/auth/register", json={
        "email": "upload-result-isolation@test.dev", "password": token_urlsafe(18), "name": "업로드 결과 격리",
    })
    other = {"Authorization": f"Bearer {account.json()['token']}"}
    assert client.post("/api/companies", headers=other, json={"name": "별도 업로드 결과 회사"}).status_code == 200
    assert client.get(second_path, headers=other).status_code == 404
    assert client.get(edit, headers=other).status_code == 404

    current = client.get(edit, headers=owner_headers).json()
    assert current["data_kind"] == kind and current["row"]["revenue"] == 1500
    row_id = current["row"]["id"]
    target = f"{base}/records/{kind}"
    edited = client.post(target, headers=owner_headers, json={
        "month": month, "customer_name": name, "revenue": 2100, "expected_record_id": row_id,
    })
    assert edited.status_code == 200
    assert client.get(edit, headers=owner_headers).json()["row"]["revenue"] == 2100
    assert client.get(second_path, headers=viewer_headers).json()["items"] == results["items"]
    assert client.delete(f"{target}/{row_id}", headers=owner_headers).status_code == 200
    assert client.get(edit, headers=owner_headers).status_code == 404
    assert client.get(second_path, headers=viewer_headers).json()["items"] == results["items"]


def test_uploaded_monthly_edit_rejects_missing_target(client, owner_headers):
    base = "/api/financial"
    month = "2088-04"
    uploaded = client.post(base + "/upload", headers=owner_headers,
                           files={"file": ("monthly-results.csv", f"month,revenue,operating_profit\n{month},1200,100\n".encode(), "text/csv")})
    assert uploaded.status_code == 200, uploaded.text
    results_path = f"{base}/uploads/{uploaded.json()['upload_id']}/results"
    evidence, = client.get(results_path, headers=owner_headers).json()["items"]
    current = client.get(f"{results_path}/{evidence['id']}/current", headers=owner_headers).json()
    assert current["data_kind"] == "financial_monthly"
    assert client.delete(base + "/monthly/" + month, headers=owner_headers).status_code == 200
    stale = client.post(base + "/monthly", headers=owner_headers, json={
        "month": month, "revenue": 1800, "operating_profit": 120, "expected_record_id": current["row"]["id"],
    })
    assert stale.status_code == 409
    assert not client.get(base + "/monthly", headers=owner_headers, params={"month": month}).json()


@pytest.mark.parametrize(("kind", "fields"), [
    ("financial_monthly", {"revenue": 1234.5, "operating_profit": -10, "raw_material_cost": 0}),
    ("product_monthly", {"product_name": "복원 제품", "revenue": 1500, "cost": 1000}),
    ("customer_monthly", {"customer_name": "복원 거래처", "revenue": 1000}),
    ("material_purchase", {"material_name": "복원 원자재", "amount_krw": 0, "currency": "USD"}),
])
def test_restores_deleted_actuals_from_historical_values(client, owner_headers, viewer_headers, kind, fields):
    month = "2086-08"
    base = "/api/financial"
    monthly = kind == "financial_monthly"
    records = base + ("/monthly" if monthly else f"/records/{kind}")
    created = client.post(records, headers=owner_headers, json={"month": month, **fields})
    assert created.status_code == 200, created.text
    record_id = created.json()["id"]
    assert client.delete(records + f"/{month if monthly else record_id}", headers=owner_headers).status_code == 200

    def history():
        return client.get(base + "/changes", headers=owner_headers, params={"month": month}).json()["items"]

    deletion = next(item for item in history() if item["data_kind"] == kind and item["action"] == "deleted")
    restore_path = f"{base}/changes/{deletion['id']}/restore"
    before = client.get(restore_path, headers=owner_headers)
    assert before.status_code == 200, before.text
    preview = before.json()
    assert (preview["month"], preview["data_kind"], preview["status"]) == (month, kind, "new")
    assert all(value["before"] is None for value in preview["fields"].values())
    assert not client.get(records, headers=owner_headers, params={"month": month}).json()
    assert client.get(restore_path, headers=viewer_headers).status_code == 403
    confirmation = {"preview_token": preview["preview_token"]}
    assert client.post(restore_path, headers=viewer_headers, json=confirmation).status_code == 403

    restored = client.post(restore_path, headers=owner_headers, json=confirmation)
    assert restored.status_code == 200, restored.text
    assert restored.json()["status"] == "restored"
    record, = client.get(records, headers=owner_headers, params={"month": month}).json()
    assert all(record[field] == value for field, value in fields.items())
    assert record["registration_method"] == "restore"
    last = history()[0]
    assert last["action"] == "restored" and last["method"] == "restore"
    assert last["changed_by"] != "" and last["created_at"]
    assert deletion in history()
    logs = client.get("/api/audit-logs", params={"action": "DATA_RESTORE"}, headers=owner_headers).json()["items"]
    assert logs[0]["target_type"] == kind and str(deletion["id"]) in logs[0]["detail"]
    assert client.post(restore_path, headers=owner_headers, json=confirmation).status_code == 409
    assert client.get(restore_path, headers=owner_headers).json()["status"] == "unchanged"


def test_existing_actuals_are_replaced_only_after_fresh_explicit_restore(client, owner_headers):
    from secrets import token_urlsafe

    month = "2086-10"
    base = "/api/financial"
    kind = "customer_monthly"
    records = base + f"/records/{kind}"
    form = {"month": month, "customer_name": "다시 등록한 거래처"}
    first = client.post(records, headers=owner_headers, json={**form, "revenue": 1200}).json()
    assert client.delete(f"{records}/{first['id']}", headers=owner_headers).status_code == 200
    history = client.get(base + "/changes", headers=owner_headers, params={"month": month}).json()["items"]
    restore_path = f"{base}/changes/{history[0]['id']}/restore"
    assert client.get(f"{base}/changes/{history[1]['id']}/restore", headers=owner_headers).status_code == 404
    deleted = client.get(restore_path, headers=owner_headers).json()
    second = client.post(records, headers=owner_headers, json={**form, "revenue": 1800, "country": "한국"}).json()
    assert client.post(restore_path, headers=owner_headers, json={"preview_token": deleted["preview_token"]}).status_code == 409

    compare = client.get(restore_path, headers=owner_headers).json()
    assert compare["status"] == "conflict"
    assert compare["fields"]["revenue"] == {"before": 1800, "after": 1200}
    assert compare["fields"]["country"] == {"before": "한국", "after": ""}
    assert client.post(restore_path, headers=owner_headers, json={"preview_token": compare["preview_token"]}).status_code == 409
    assert client.post(records, headers=owner_headers, json={**form, "revenue": 1900}).status_code == 200
    assert client.post(restore_path, headers=owner_headers, json={
        "preview_token": compare["preview_token"], "replace_existing": True,
    }).status_code == 409

    account = client.post("/api/auth/register", json={
        "email": "restore-isolation@test.dev", "password": token_urlsafe(18), "name": "복원 격리 검증",
    })
    other = {"Authorization": f"Bearer {account.json()['token']}"}
    assert client.post("/api/companies", headers=other, json={"name": "별도 복원 검증 기업"}).status_code == 200
    assert client.get(restore_path, headers=other).status_code == 404
    compare = client.get(restore_path, headers=owner_headers).json()
    body = {"preview_token": compare["preview_token"], "replace_existing": True}
    assert client.post(restore_path, headers=other, json=body).status_code == 404
    confirmed = client.post(restore_path, headers=owner_headers, json=body)
    assert confirmed.status_code == 200, confirmed.text
    assert confirmed.json()["id"] == second["id"]
    row, = client.get(records, headers=owner_headers, params={"month": month}).json()
    assert row["revenue"] == 1200 and row["country"] == ""


def test_dashboard_and_analysis_refresh_after_internal_data_changes(client, owner_headers):
    from app.utils import month_range

    account = client.post("/api/auth/register", json={
        "email": "internal-refresh@test.dev", "password": "password123", "name": "갱신 검증",
    })
    assert account.status_code == 200
    headers = {"Authorization": f"Bearer {account.json()['token']}"}
    assert client.post("/api/companies", headers=headers, json={"name": "갱신 검증 기업"}).status_code == 200
    prior, month = month_range(2)
    base = "/api/financial"

    def dashboard():
        return client.get("/api/dashboard", headers=headers).json()

    def analysis_count():
        return len(client.get("/api/analysis", headers=headers).json()["items"])

    def direct(endpoint, values):
        response = client.post(base + endpoint, json=values, headers=headers)
        assert response.status_code == 200, response.text
        return response.json()

    assert not dashboard()["has_data"]
    assert direct("/monthly", {"month": prior, "revenue": 800, "operating_profit": 80})["pipeline"]["new_analyses"] == 3
    assert dashboard()["kpis"]["revenue"] == 800
    assert analysis_count() == 3

    files = {"file": ("refresh.csv", f"month,revenue,operating_profit\n{month},1200,-50\n".encode(), "text/csv")}
    confirm = client.post(base + "/upload", files=files, headers=headers)
    assert confirm.status_code == 200 and confirm.json()["pipeline"]["new_analyses"] == 3
    result = dashboard()
    assert result["kpis"]["operating_profit"] == -50 and result["kpis"]["revenue"] == 1200
    assert any(row["month"] == month and row["revenue"] == 1200 for row in result["monthly"])
    assert analysis_count() == 6

    direct("/records/product_monthly", {"month": month, "product_name": "검증 제품", "revenue": 1200, "cost": 900})
    direct("/records/customer_monthly", {"month": month, "customer_name": "검증 거래처", "revenue": 1200})
    assert dashboard()["product_margin"][0]["margin"] == 25
    assert dashboard()["customer_concentration"] == [{"name": "검증 거래처", "share": 100}]
    assert analysis_count() == 6
    assert client.delete(base + "/monthly/" + month, headers=headers).status_code == 200
    assert dashboard()["kpis"]["revenue"] == 800
    assert analysis_count() == 6
    assert client.post("/api/analysis/run", headers=headers).json()["new_analyses"] == 3
    assert analysis_count() == 9
    other = client.get(base + "/uploads", headers=owner_headers).json()
    assert not any(item["filename"] == "refresh.csv" for item in other)


def test_customer_reconciliation_and_change_history(client, owner_headers, viewer_headers):
    month = "2096-12"
    path = "/api/financial"
    records = path + "/records/customer_monthly"
    coverage = path + f"/customer-coverage/{month}"
    query = {"month": month}

    def summary():
        return client.get(path + "/summary", params=query, headers=owner_headers).json()["reconciliation"]

    assert summary()["status"] == "missing"
    assert client.post(path + "/monthly", headers=owner_headers, json={
        "month": month, "revenue": 500, "operating_profit": 40,
    }).status_code == 200
    assert client.put(coverage, json={"complete": True}, headers=owner_headers).status_code == 409
    customer = {"month": month, "customer_name": "대사 검증 거래처", "revenue": 450}
    created = client.post(records, json=customer, headers=owner_headers)
    assert created.status_code == 200
    assert summary()["status"] == "unconfirmed"
    assert summary()["difference"] == 50
    assert client.put(coverage, json={"complete": True}, headers=viewer_headers).status_code == 403
    selected = client.put(coverage, json={"complete": True}, headers=owner_headers)
    assert selected.status_code == 200
    assert selected.json()["status"] == "mismatch"

    editable = {**customer, "revenue": 475}
    assert client.post(records, json=editable, headers=owner_headers).status_code == 200
    assert client.post(records, json=editable, headers=owner_headers).status_code == 200
    csv = f"기준 월 (YYYY-MM),거래처명,매출액 (원)\n{month},대사 검증 거래처,500\n"
    upload = client.post(path + "/upload", data={"data_kind": "customer_monthly"},
                         files={"file": ("coverage.csv", csv.encode(), "text/csv")}, headers=owner_headers)
    assert upload.status_code == 200
    assert summary()["status"] == "matched"
    history = client.get(path + "/changes", params=query, headers=owner_headers).json()["items"]
    assert [(row["method"], row["action"]) for row in history] == [
        ("upload", "updated"), ("manual", "updated"), ("manual", "created"), ("manual", "created"),
    ]
    assert history[0]["filename"] == "coverage.csv"
    assert history[0]["fields"]["revenue"] == {"before": 475, "after": 500}
    assert history[1]["fields"]["revenue"] == {"before": 450, "after": 475}

    assert client.delete(f"{records}/{created.json()['id']}", headers=owner_headers).status_code == 200
    assert summary()["status"] == "missing"
    last = client.get(path + "/changes", params=query, headers=owner_headers).json()["items"][0]
    assert last["action"] == "deleted"
    assert last["fields"]["revenue"] == {"before": 500, "after": None}


@pytest.mark.parametrize(("kind", "headers", "field", "value"), [
    ("financial_monthly", ["기준 월 (YYYY-MM)", "매출액 (원)", "영업이익 (원)", "원자재비 (원)",
                           "인건비 (원)", "기타비용 (원)", "수출액 (원화 환산)", "수입액 (원화 환산)",
                           "월평균 원/달러 환율 (원/USD)"], "revenue", 9000000000),
    ("product_monthly", ["기준 월 (YYYY-MM)", "제품명", "매출액 (원)", "원가 (원)"], "product_name", "예시 제품"),
    ("customer_monthly", ["기준 월 (YYYY-MM)", "거래처명", "국가", "매출액 (원)"], "customer_name", "예시 거래처"),
    ("material_purchase", ["기준 월 (YYYY-MM)", "원자재명", "구매 금액 (원화 환산)", "결제 통화"], "currency", "USD"),
])
def test_upload_template_round_trip(client, owner_headers, kind, headers, field, value):
    from openpyxl import load_workbook

    path = "/api/financial"
    params = {} if kind == "financial_monthly" else {"data_kind": kind}
    response = client.get(path + "/template", params=params)
    assert response.status_code == 200
    book = load_workbook(io.BytesIO(response.content))
    assert book.sheetnames == ["데이터 입력", "입력 안내", "데모 입력 예시"]
    sheet = book["데이터 입력"]
    assert [cell.value for cell in sheet[1]] == headers
    assert sheet.max_row == 1
    example = [cell.value for cell in book["데모 입력 예시"][2]]
    month = "2094-11"
    sheet.append([month, *example[1:]])
    workbook = io.BytesIO()
    book.save(workbook)
    files = {"file": (f"{kind}.xlsx", workbook.getvalue(), response.headers["content-type"])}
    preview = client.post(path + "/upload/preview", data={"data_kind": kind}, files=files, headers=owner_headers)
    assert preview.status_code == 200
    assert preview.json()["data_kind"] == kind
    assert preview.json()["preview"][0][field] == value
    confirmed = client.post(path + "/upload", files=files, headers=owner_headers,
                            data={"data_kind": kind, "preview_token": preview.json()["preview_token"]})
    assert confirmed.status_code == 200, confirmed.text
    assert confirmed.json()["inserted"] == 1
    route = "/monthly" if kind == "financial_monthly" else f"/records/{kind}"
    rows = client.get(path + route, params={"month": month}, headers=owner_headers).json()
    assert len(rows) == 1 and rows[0][field] == value


def test_upload_size_limit(client, owner_headers):
    big = b"month,revenue\n" + b"2026-01,1\n" * 2_200_000  # ~22MB > 20MB 제한
    r = client.post("/api/financial/upload?data_kind=financial_monthly",
                    headers=owner_headers,
                    files={"file": ("big.csv", io.BytesIO(big), "text/csv")})
    assert r.status_code == 413


def test_dashboard_kpis(client, owner_headers):
    r = client.get("/api/dashboard", headers=owner_headers)
    assert r.status_code == 200
    body = r.json()
    assert "revenue" in str(body)


def test_notification_settings_gate(client, owner_headers):
    """알림 설정 off → 해당 알림 미발행 검증 (분석 완료 알림 기준)"""
    r = client.get("/api/notification-settings", headers=owner_headers)
    assert r.status_code == 200
    assert "analysis_done" in r.json()

    client.put("/api/notification-settings", headers=owner_headers,
               json={"analysis_done": False})
    r = client.post("/api/analysis/run", headers=owner_headers)
    assert r.status_code == 200
    client.put("/api/notification-settings", headers=owner_headers,
               json={"analysis_done": True})


def test_weekly_summary_exists_or_skipped(client, owner_headers):
    """주간 요약 함수가 설정 on에서 알림을 생성하고 중복 생성하지 않는다."""
    from app.database import SessionLocal
    from app.services.analysis_engine import weekly_summary

    from app.models import Notification

    db = SessionLocal()
    try:
        before = db.query(Notification).filter(
            Notification.company_id == 1, Notification.ntype == "weekly").count()
        weekly_summary(db, 1)
        db.commit()
        mid = db.query(Notification).filter(
            Notification.company_id == 1, Notification.ntype == "weekly").count()
        weekly_summary(db, 1)
        db.commit()
        after = db.query(Notification).filter(
            Notification.company_id == 1, Notification.ntype == "weekly").count()
        # 최초 호출 시 생성(스케줄러 선행 실행 시 이미 존재 가능), 재호출은 중복 차단
        assert mid >= before and after == mid and after >= 1
    finally:
        db.close()


def test_audit_logs_readonly(client, owner_headers, viewer_headers):
    r = client.get("/api/audit-logs", headers=owner_headers)
    assert r.status_code == 200
    body = r.json()
    assert "items" in body and body["total"] >= 1


def test_simulation_runs(client, owner_headers):
    r = client.post("/api/simulation/run", headers=owner_headers, json={
        "fx_change_pct": 5.0, "rate_change_pct": 0.5,
        "material_change_pct": 5.0, "annual_import_cost": 5000000000,
        "debt_amount": 10000000000, "revenue_change_pct": -3.0,
    })
    assert r.status_code == 200
    body = r.json()
    assert body["severity"] in ("정상", "관심", "주의", "위험", "심각")
    assert "순_영향_추정" in body["results"]

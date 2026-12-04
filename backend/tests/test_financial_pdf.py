import io
import json
from datetime import date

import pytest
from fpdf import FPDF
from openpyxl import load_workbook
from pypdf import PageObject

from app.services.financial_pdf import _period
from app.services.report_service import _font_path


UPLOAD = "/api/financial/upload"


@pytest.fixture
def statement_file():
    font = _font_path()
    if not font:
        pytest.skip("한글 PDF 테스트용 글꼴이 필요합니다.")

    def make(period, *lines, unit="천원"):
        pdf = FPDF()
        pdf.add_page()
        pdf.add_font("korean", fname=font)
        pdf.set_font("korean", size=11)
        for line in ["손 익 계 산 서", period, f"(단위: {unit})", *lines]:
            pdf.cell(0, 9, line, new_x="LMARGIN", new_y="NEXT")
        return {"file": ("손익계산서.pdf", bytes(pdf.output()), "application/pdf")}

    return make


def test_pdf_previews_source_corrects_amount_and_confirms(client, owner_headers, viewer_headers, statement_file):
    month = "2096-02"
    files = statement_file("2096년 2월 1일부터 2096년 2월 29일까지", "I. 매출액 1,234", "영업이익(손실) (45)", "인건비 0")
    response = client.post(UPLOAD + "/preview", headers=owner_headers, files=files)
    assert response.status_code == 200, response.text
    preview = response.json()
    assert preview["pdf"]["fields"]["revenue"] == {"page": 1, "value": "1234000", "original": "1,234"}
    assert preview["pdf"]["unit"] == "천원"
    assert preview["preview"] == [{"month": month, "revenue": 1234000, "operating_profit": -45000, "labor_cost": 0}]
    assert client.post(UPLOAD + "/preview", headers=viewer_headers, files=files).status_code == 403

    edits = {"pdf_values": json.dumps({"revenue": "1240000"})}
    assert client.post(UPLOAD, headers=owner_headers, files=files, data=edits).status_code == 400
    stale = client.post(UPLOAD, headers=owner_headers, files=files, data={**edits, "preview_token": preview["preview_token"]})
    assert stale.status_code == 409
    assert not client.get("/api/financial/monthly", headers=owner_headers, params={"month": month}).json()

    revised = client.post(UPLOAD + "/preview", headers=owner_headers, files=files, data=edits).json()
    assert revised["preview"][0]["revenue"] == 1240000
    saved = client.post(UPLOAD, headers=owner_headers, files=files, data={**edits, "preview_token": revised["preview_token"]})
    assert saved.status_code == 200, saved.text
    assert saved.json()["inserted"] == 1
    rows = client.get("/api/financial/monthly", headers=owner_headers, params={"month": month}).json()
    assert rows[0]["revenue"] == 1240000
    history = client.get("/api/financial/uploads", headers=owner_headers).json()
    assert history[0]["file_type"] == "pdf"


def test_pdf_blocks_other_periods_unknown_units_and_unrelated_upload_kinds(client, owner_headers, statement_file):
    for period, unit in [("2026년 연간", "원"), ("2026년 3분기", "원"), ("기준 월: 2026-11", "USD")]:
        files = statement_file(period, "매출액 30", "영업이익 12", unit=unit)
        preview = client.post(UPLOAD + "/preview", headers=owner_headers, files=files).json()
        assert preview["pdf"]["blocked_reason"]
        assert not preview["can_confirm"] and preview["preview_token"] is None
        assert client.post(UPLOAD, headers=owner_headers, files=files).status_code == 400

    files = statement_file("2026년 11월", "매출액 1,234 900", "영업이익 12")
    assert client.post(UPLOAD + "/preview", headers=owner_headers, files=files,
                       data={"data_kind": "product_monthly"}).status_code == 400
    preview = client.post(UPLOAD + "/preview", headers=owner_headers, files=files).json()
    assert preview["pdf"]["ambiguous_fields"] == ["revenue"]
    assert not preview["can_confirm"]
    report = client.post(UPLOAD + "/preview", params={"format": "xlsx"}, headers=owner_headers, files=files)
    assert report.status_code == 200, report.text
    workbook = load_workbook(io.BytesIO(report.content))
    assert workbook.active["A1"].value == "원본 쪽"
    assert workbook.active["A2"].value == 1
    assert workbook.active["D2"].value == "매출액 (원)"
    workbook.close()
    revised = client.post(UPLOAD + "/preview", headers=owner_headers, files=files,
                          data={"pdf_values": '{"revenue":"1234000"}'}).json()
    assert revised["can_confirm"]
    assert revised["preview"][0]["revenue"] == 1234000


def test_pdf_preview_reads_korean_text_with_embedded_nulls(client, owner_headers, statement_file, monkeypatch):
    original_extract = PageObject.extract_text

    def extract_with_nulls(page, *args, **kwargs):
        # Noto Sans CJK에서 관찰된 널 문자 혼입을 플랫폼과 관계없이 재현한다.
        return "\x00".join(original_extract(page, *args, **kwargs))

    monkeypatch.setattr(PageObject, "extract_text", extract_with_nulls)
    files = statement_file("기준 월: 2096년 3월", "매출액 2,500", "영업이익 (10)")
    response = client.post(UPLOAD + "/preview", headers=owner_headers, files=files)
    assert response.status_code == 200, response.text
    preview = response.json()
    assert preview["can_confirm"]
    assert preview["pdf"]["period"] == "2096년 3월"
    assert preview["pdf"]["unit"] == "천원"
    assert preview["preview"] == [{"month": "2096-03", "revenue": 2500000, "operating_profit": -10000}]


def test_standard_annual_pdf_previews_amounts_without_allowing_registration(client, owner_headers, statement_file, monkeypatch):
    extracted = "\n".join([
        "2096년 01월 01일 부터   법인명 예시 기업",
        "표준손익계산서",
        "2096년 12월 31일 까지   (일반법인용)",
        "(단위 : 원)",
        "계 정 과 목  코드  금 액    계 정 과 목  코드  금 액",
        "I.매출액  001  12,345,678  99.유형자산처분손실  100  42",
        "Ⅴ.영업손익  129  -234,567",
    ])
    monkeypatch.setattr(PageObject, "extract_text", lambda *args, **kwargs: extracted)
    files = statement_file("2096년 연간")
    response = client.post(UPLOAD + "/preview", headers=owner_headers, files=files)
    assert response.status_code == 200, response.text
    preview = response.json()
    assert preview["pdf"]["fields"] == {
        "revenue": {"page": 1, "value": "12345678", "original": "12,345,678"},
        "operating_profit": {"page": 1, "value": "-234567", "original": "-234,567"},
    }
    assert preview["pdf"]["month"] is None
    assert preview["pdf"]["blocked_reason"]
    assert not preview["can_confirm"] and preview["preview_token"] is None
    assert client.post(UPLOAD, headers=owner_headers, files=files).status_code == 400


@pytest.mark.parametrize(("period", "month"), [
    ("기준 월: 2026년 11월", "2026-11"),
    ("2026.11.01 ~ 2026.11.30", "2026-11"),
    ("2026-11-01 ~ 2026-11-10", None),
    ("2026년 1월 1일 ~ 2026년 12월 31일", None),
    ("2026년 11월 누계", None),
    ("2026년 11월 ~ 2026년 12월", None),
])
def test_statement_month_requires_one_full_month(period, month):
    assert _period([period])[0] == month

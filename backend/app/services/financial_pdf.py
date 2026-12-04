"""텍스트형 손익계산서에서 월별 재무 등록 후보를 추출한다."""

import calendar
import io
import re
import unicodedata
from decimal import Decimal

from pypdf import PdfReader
from pypdf.errors import PdfReadError


PDF_FIELDS = {
    "revenue": r"매출액?|영업수익",
    "operating_profit": r"영업이익(?:\(손실\))?|영업손실",
    "raw_material_cost": r"원자재비",
    "labor_cost": r"인건비",
    "other_cost": r"기타비용",
}
ITEM = re.compile(
    r"^(?:(?:[IVX]+|\d+)[.)]\s*)?"
    + "(?:" + "|".join(f"(?P<{field}>{label})" for field, label in PDF_FIELDS.items()) + ")"
    + r"\s+(?P<amount>.+)$"
)
NUMBER = r"(?:\d{1,3}(?:,\d{3})+|\d{1,25})(?:\.\d{1,6})?"
AMOUNT = re.compile(rf"(?:[+\-△▲]?\s*{NUMBER}|\(\s*{NUMBER}\s*\))")
STANDARD_TITLE = re.compile(r"표준\s*손\s*익\s*계\s*산\s*서")
STANDARD_COLUMNS = re.compile(r"(?:계\s*정\s*과\s*목\s*코드\s*금\s*액\s*){2}")
STANDARD_ITEM = re.compile(
    rf"^(?:[IVX]+|\d+)[.)]\s*(?P<label>매출액|영업손익)\s+\d{{3}}\s+(?P<amount>{AMOUNT.pattern})"
    r"(?=\s+(?:[IVX]+|\d+)[.)]\s*\D|$)"
)
UNITS = {"원": 1, "천원": 1_000, "만원": 10_000, "백만원": 1_000_000, "억원": 100_000_000}
DATE = r"(?<!\d)(\d{4})\s*(?:년\s*|[./-]\s*)(1[0-2]|0?[1-9])(?!\d)"
DAY = re.compile(DATE + r"\s*(?:월\s*|[./-]\s*)(3[01]|[12]\d|0?[1-9])(?!\d)\s*일?")
MONTH = re.compile(DATE + r"(?:\s*월)?")
NON_MONTHLY = re.compile(r"연간|연도별|분기|반기|누적|누계|사업연도")
TITLE = r"손\s*익\s*계\s*산\s*서"
HEADER_PREFIX = re.compile(rf"^(?:(?:월별\s*)?(?:포괄\s*)?{TITLE}|대상\s*기간|대상\s*월|기준\s*월|보고\s*기간|기간)\s*[:：]?\s*")
UNIT_MARK = re.compile(r"단위\s*:\s*([가-힣A-Za-z]+(?:\s+원(?![가-힣A-Za-z]))?)")
COMPARISON = re.compile(r"전\s*(?:기|월|년)")
MAX_PAGES = 30
MAX_PAGE_STREAM_BYTES = 2 * 1024 * 1024


def _period(headers: list[str]) -> tuple[str | None, str | None]:
    header = " ".join(headers)
    days = list(DAY.finditer(header))
    if days:
        display = " ~ ".join(item.group(0).strip() for item in days)
        if (len(days) == 2 and not NON_MONTHLY.search(header)
                and re.fullmatch(r"\s*(?:부터|~|–|—|-)\s*", header[days[0].end():days[1].start()])):
            start, end = (tuple(map(int, item.groups())) for item in days)
            if start[:2] == end[:2] and start[0] and start[2] == 1 and end[2] == calendar.monthrange(*end[:2])[1]:
                return f"{start[0]:04d}-{start[1]:02d}", display
        return None, display

    mentions = [match.group(0).strip() for match in MONTH.finditer(header)]
    if len(mentions) == 1 and not NON_MONTHLY.search(header):
        for line in headers:
            match = MONTH.fullmatch(HEADER_PREFIX.sub("", UNIT_MARK.sub("", line)).strip(" ():"))
            if match and int(match[1]):
                return f"{int(match[1]):04d}-{int(match[2]):02d}", mentions[0]
    if mentions:
        return None, " / ".join(mentions)
    year = re.search(r"\d{4}\s*년(?:도)?(?:\s*(?:연간|[1-4]\s*분기|상반기|하반기))?", header)
    return None, year.group() if year else None


def _statement(lines: list[str], page: int) -> dict:
    items = [(index, match) for index, line in enumerate(lines) if (match := ITEM.fullmatch(line))]
    headers = lines[:items[0][0]] if items else lines
    month, period = _period(headers)
    units = {mark.replace(" ", "") for line in headers for mark in UNIT_MARK.findall(line)}
    unit = next(iter(units)) if len(units) == 1 else None
    fields, ambiguous, seen = {}, set(), set()
    comparative = any(COMPARISON.search(line) for line in headers)
    amount_rows = [
        (field, match[field], match["amount"])
        for _, match in items for field in PDF_FIELDS if match[field] is not None
    ]
    if month is None and any(STANDARD_TITLE.fullmatch(line) for line in headers) and any(
        STANDARD_COLUMNS.fullmatch(line) for line in headers
    ):
        # 표준 서식은 왼쪽 계정의 코드와 금액 뒤에 오른쪽 계정이 이어질 수 있다.
        amount_rows = [
            ("revenue" if match["label"] == "매출액" else "operating_profit", match["label"], match["amount"])
            for line in lines if (match := STANDARD_ITEM.match(line))
        ]
    for field, label, amount in amount_rows:
        raw = amount.strip()
        if comparative or field in seen or len(raw) > 40 or not AMOUNT.fullmatch(raw):
            ambiguous.add(field)
            fields.pop(field, None)
        elif unit in UNITS:
            value = Decimal(re.sub(r"[\s,()△▲]", "", raw))
            if raw.startswith(("(", "△", "▲")) or label == "영업손실":
                value = -abs(value)
            fields[field] = {"value": format(value * UNITS[unit], "f"), "page": page, "original": raw}
        seen.add(field)

    reason = None
    if month is None:
        reason = "PDF에서 단일 월 전체의 실적 기간을 확인할 수 없습니다. 연간·분기·누계 자료는 월별 실적으로 등록할 수 없습니다."
    elif unit not in UNITS:
        reason = "원화 금액 단위를 확인할 수 없습니다. 단위가 명시된 PDF를 선택하세요."
    elif not items:
        reason = "손익계산서에서 등록할 수 있는 계정 행을 찾지 못했습니다."
    return {"month": month, "period": period, "unit": unit, "page": page,
            "fields": fields, "ambiguous_fields": sorted(ambiguous), "blocked_reason": reason}


def extract_financial_pdf(content: bytes) -> dict:
    """손익계산서 페이지의 기간·금액·원본 위치와 등록 가능 여부를 반환한다."""
    if not content.startswith(b"%PDF-"):
        raise ValueError("PDF 파일 형식이 올바르지 않습니다.")
    statements, has_text = [], False
    try:
        reader = PdfReader(io.BytesIO(content))
        if reader.is_encrypted:
            raise ValueError("암호가 설정된 PDF입니다. 잠금이 해제된 파일을 선택하세요.")
        if len(reader.pages) > MAX_PAGES:
            raise ValueError(f"PDF는 {MAX_PAGES}쪽까지 읽을 수 있습니다. 손익계산서 쪽만 선택해 저장하세요.")
        for number, page in enumerate(reader.pages, start=1):
            stream = page.get_contents()
            if stream is None:
                continue
            if len(stream.get_data()) > MAX_PAGE_STREAM_BYTES:
                raise ValueError("내용이 너무 복잡한 PDF입니다. 손익계산서를 간단한 PDF로 다시 저장하세요.")
            extracted = page.extract_text(extraction_mode="layout", layout_mode_space_vertically=False)
            # 일부 CJK 글꼴의 추출 문자열에 섞인 널 문자를 제거하고 줄 경계는 유지한다.
            text = unicodedata.normalize("NFKC", extracted.replace("\x00", "")).replace("−", "-")
            has_text |= bool(text.strip())
            lines = [" ".join(line.split()) for line in text.splitlines() if line.strip()]
            if any(re.fullmatch(rf"(?:[가-힣 ]{{0,15}}){TITLE}(?:\s+.*)?", line) for line in lines):
                statements.append(_statement(lines, number))
    except (PdfReadError, OSError, TypeError, KeyError, IndexError, RecursionError, OverflowError):
        raise ValueError("PDF를 읽을 수 없습니다. 손익계산서 PDF 파일을 확인하세요.") from None

    if not has_text:
        raise ValueError("읽을 수 있는 텍스트가 없습니다. 스캔 이미지 대신 텍스트를 선택할 수 있는 PDF를 사용하세요.")
    if not statements:
        raise ValueError("PDF에서 손익계산서 제목을 찾지 못했습니다. 손익계산서가 포함된 파일을 선택하세요.")
    if len(statements) > 1:
        raise ValueError("손익계산서가 여러 쪽에서 확인되었습니다. 등록할 한 달의 손익계산서 쪽만 저장해 선택하세요.")
    return statements[0]

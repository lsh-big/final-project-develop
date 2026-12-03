import json
from secrets import token_urlsafe

import httpx
import pytest

from app.services import llm_provider


ASSISTANT = "/api/financial/assistant"


def test_assistant_uses_existing_totals_and_company_scoped_history(client, owner_headers, viewer_headers, monkeypatch):
    monkeypatch.setattr(llm_provider, "FINANCIAL_ASSISTANT_LLM_ENABLED", False)
    month = "2093-10"
    financial = "/api/financial/monthly"
    for revenue in (500_000_000, 520_000_000):
        response = client.post(financial, headers=owner_headers, json={
            "month": month, "revenue": revenue, "operating_profit": 50_000_000,
        })
        assert response.status_code == 200, response.text
    response = client.post("/api/financial/records/customer_monthly", headers=owner_headers, json={
        "month": month, "customer_name": "대사 검증 거래처", "revenue": 480_000_000,
    })
    assert response.status_code == 200, response.text

    question = {"month": "2093-11", "question": "10월 월별 총매출과 거래처 매출 합계가 왜 달라?"}
    response = client.post(ASSISTANT, headers=viewer_headers, json=question)
    assert response.status_code == 200, response.text
    result = response.json()
    details = client.get("/api/financial/summary", headers=owner_headers, params={"month": month}).json()["reconciliation"]
    assert result["mode"] == "rules"
    assert result["month"] == month
    assert result["intent"] == "reconciliation"
    assert result["reconciliation"] == details
    assert details["difference"] == 40_000_000 and details["status"] == "unconfirmed"
    assert "확정할 수 없습니다" in result["answer"]
    assert {row["data_kind"] for row in result["changes"]} == {"financial_monthly", "customer_monthly"}
    assert result["sources"] == ["financial_monthly", "customer_monthly", "changes"]

    history_question = {"month": month, "question": "이번 달에 무엇이 바뀌었어?"}
    result = client.post(ASSISTANT, headers=owner_headers, json=history_question).json()
    history = client.get("/api/financial/changes", headers=owner_headers, params={"month": month}).json()
    assert result["intent"] == "changes"
    assert result["changes"] == history["items"][:5]
    assert result["reconciliation"] is None
    assert client.post(ASSISTANT, json=question).status_code == 401

    account = client.post("/api/auth/register", json={
        "email": "assistant-isolation@test.dev", "password": token_urlsafe(18), "name": "분석 격리 검증",
    })
    assert account.status_code == 200, account.text
    other = {"Authorization": f"Bearer {account.json()['token']}"}
    assert client.post(ASSISTANT, headers=other, json=question).status_code == 400
    assert client.post("/api/companies", headers=other, json={"name": "별도 분석 검증 기업"}).status_code == 200
    empty = client.post(ASSISTANT, headers=other, json=question).json()
    assert empty["reconciliation"]["status"] == "missing" and empty["changes"] == []


@pytest.mark.parametrize(("question", "status", "month"), [
    ("지난달 변경 이력", 200, "2025-12"),
    ("2025년 12월 변경 이력", 200, "2025-12"),
    ("10월과 11월 매출 대사", 400, None),
    ("2025년 변경 이력", 400, None),
    ("13월 변경 이력", 400, None),
    ("   ", 400, None),
])
def test_assistant_validates_one_month(client, owner_headers, question, status, month):
    result = client.post(ASSISTANT, headers=owner_headers, json={"month": "2026-01", "question": question})
    assert result.status_code == status, result.text
    if month:
        assert result.json()["month"] == month


def test_assistant_llm_is_opt_in_and_falls_back_on_provider_error(client, owner_headers, monkeypatch):
    monkeypatch.setattr(llm_provider, "FINANCIAL_ASSISTANT_LLM_ENABLED", True)
    monkeypatch.setattr(llm_provider, "LLM_BASE_URL", "https://model.test/v1/")
    monkeypatch.setattr(llm_provider, "LLM_API_KEY", token_urlsafe(18))
    monkeypatch.setattr(llm_provider, "LLM_MODEL", "assistant-test")
    question = {"month": "2093-12", "question": "매출 대사 확인"}
    messages = []

    def reply(url, **kwargs):
        assert url == "https://model.test/v1/chat/completions"
        assert kwargs["json"]["response_format"] == {"type": "json_object"}
        messages.append(json.loads(kwargs["json"]["messages"][1]["content"]))
        return httpx.Response(200, request=httpx.Request("POST", url), json={
            "choices": [{"message": {"content": '{"intent":"reconciliation","focus":"changes","answer":"임의 금액"}'}}],
        })

    monkeypatch.setattr(llm_provider.httpx, "post", reply)
    result = client.post(ASSISTANT, headers=owner_headers, json=question).json()
    assert result["mode"] == "llm" and "변경 이력" in result["next_step"]
    assert "임의 금액" not in result["answer"]
    assert messages == [{
        "question": question["question"], "reconciliation_status": "missing",
        "recent_change_count": 0, "recent_revenue_change_count": 0,
    }]

    def timeout(*args, **kwargs):
        raise httpx.ReadTimeout("테스트 타임아웃")

    monkeypatch.setattr(llm_provider.httpx, "post", timeout)
    fallback = client.post(ASSISTANT, headers=owner_headers, json=question).json()
    assert fallback["mode"] == "rules"
    assert fallback["reconciliation"] == result["reconciliation"]
    unsupported = client.post(ASSISTANT, headers=owner_headers, json={**question, "question": "오늘 기온은?"}).json()
    assert unsupported["intent"] == "unsupported" and unsupported["sources"] == []

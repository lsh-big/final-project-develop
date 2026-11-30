"""내부 데이터 관리의 예정·기준일·월별 마감 흐름을 검증한다."""

BASE = "/api/financial/workspace"


def test_settlement_window_excludes_completed_from_totals(client, owner_headers, viewer_headers):
    path = BASE + "/settlements"
    receive = {"counterparty": "검증 수취처", "direction": "receive", "currency": "usd",
               "amount": "100000.10", "due_on": "2095-11-25"}
    pay = {**receive, "counterparty": "검증 지급처", "direction": "pay", "amount": "70000.02", "due_on": "2095-11-10"}
    assert client.post(path, json=receive, headers=viewer_headers).status_code == 403
    assert client.post(path, json={**receive, "amount": "1.001"}, headers=owner_headers).status_code == 422
    assert client.post(path, json=receive, headers=owner_headers).status_code == 201
    created = client.post(path, json=pay, headers=owner_headers)
    assert created.status_code == 201
    assert client.post(path, json={**receive, "due_on": "2095-12-01"}, headers=owner_headers).status_code == 201
    params = {"start": "2095-11-01", "end": "2095-11-30"}
    data = client.get(path, params=params, headers=viewer_headers).json()
    assert [row["due_on"] for row in data["items"]] == ["2095-11-10", "2095-11-25"]
    assert data["totals"] == [{"currency": "USD", "receive": "100000.10", "pay": "70000.02", "net": "30000.08"}]
    target = path + f"/{created.json()['id']}/complete"
    assert client.patch(target, headers=owner_headers).status_code == 200
    assert client.patch(target, headers=owner_headers).status_code == 200
    data = client.get(path, params=params, headers=viewer_headers).json()
    assert data["items"][0]["status"] == "completed"
    assert data["totals"][0]["pay"] == "0.00"


def test_loan_lists_recent_balance_per_reference_at_selected_date(client, owner_headers):
    path = BASE + "/loans"
    previous = {"loan_ref": "qa-loan", "lender": "검증 금융사", "currency": "KRW",
                "balance": "12000000", "rate": "4.125", "rate_type": "variable",
                "as_of": "2095-11-01", "repricing_on": "2095-12-05"}
    assert client.post(path, json=previous, headers=owner_headers).status_code == 201
    assert client.post(path, json={**previous, "loan_ref": "QA-LOAN"}, headers=owner_headers).status_code == 409
    assert client.post(path, json={**previous, "as_of": "2095-11-20", "balance": "9000000"},
                       headers=owner_headers).status_code == 201
    early = client.get(path, params={"as_of": "2095-11-15"}, headers=owner_headers).json()
    later = client.get(path, params={"as_of": "2095-11-20"}, headers=owner_headers).json()
    assert early["items"][0]["balance"] == "12000000.00"
    assert later["items"][0]["balance"] == "9000000.00"
    assert later["items"][0]["repricing_days"] == 15
    assert later["totals"] == [{"currency": "KRW", "balance": "9000000.00"}]


def test_monthly_close_requires_note_and_rechecks_changed_values(client, owner_headers, viewer_headers):
    month = "2095-11"
    path = BASE + f"/closing/{month}"
    state = client.get(path, headers=viewer_headers).json()
    assert state["status"] == "open" and not state["can_confirm"]
    record = {"month": month, "revenue": 1000, "operating_profit": 100}
    assert client.post("/api/financial/monthly", json=record, headers=owner_headers).status_code == 200
    state = client.get(path, headers=owner_headers).json()
    payload = {"revision": state["revision"], "note": "거래처 자료 확인 예정"}
    assert client.post(path, json=payload, headers=viewer_headers).status_code == 403
    assert client.post(path, json={**payload, "note": ""}, headers=owner_headers).status_code == 400
    closed = client.post(path, json=payload, headers=owner_headers)
    assert closed.status_code == 200
    assert closed.json()["status"] == "closed"
    assert closed.json()["last_confirmation"]["note"] == payload["note"]
    assert client.post("/api/financial/monthly", json={**record, "operating_profit": 250},
                       headers=owner_headers).status_code == 200
    assert client.post(path, json=payload, headers=owner_headers).status_code == 409
    changed = client.get(path, headers=owner_headers).json()
    assert changed["status"] == "review" and changed["changed_items"] == ["financial_monthly"]
    assert client.post(path, json={**payload, "revision": changed["revision"]},
                       headers=owner_headers).json()["status"] == "closed"

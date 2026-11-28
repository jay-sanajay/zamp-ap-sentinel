from decimal import Decimal

import pytest

from app.money import to_money


def test_health(client):
    r = client.get("/api/health")
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "ok"
    assert body["database"] == "ok"
    assert body["counts"]["vendors"] == 5
    assert body["counts"]["purchase_orders"] == 8
    assert body["counts"]["invoice_runs"] == 1
    assert body["models"] == {"extraction": "gemini-3.5-flash-lite", "triage": "gemini-3.5-flash-lite"}
    assert body["billing_tier"] == "Free Tier" and body["llm_provider"].startswith("Google Gemini")


def test_vendors_seeded(client):
    vendors = client.get("/api/vendors").json()
    assert len(vendors) == 5
    statuses = [v["status"] for v in vendors]
    assert statuses.count("APPROVED") == 4 and statuses.count("SUSPENDED") == 1
    assert all(v["aliases"] for v in vendors)
    assert vendors[0]["default_tolerance_pct"] == "2.00"
    assert vendors[0]["default_tolerance_abs"] == "8000.00"


def test_pos_seeded_with_exact_money(client):
    pos = {p["po_number"]: p for p in client.get("/api/pos").json()}
    assert set(pos) == {f"PO-2026-100{i}" for i in range(1, 9)}

    # Money is serialised as exact strings, never floats.
    for p in pos.values():
        for k in ("total_amount", "invoiced_amount_to_date", "remaining_amount"):
            assert isinstance(p[k], str)
        line_sum = sum(Decimal(li["total"]) for li in p["line_items"])
        assert line_sum == Decimal(p["total_amount"])

    assert pos["PO-2026-1001"]["status"] == "OPEN"
    assert pos["PO-2026-1001"]["total_amount"] == "848000.00"
    split = pos["PO-2026-1002"]
    assert split["status"] == "PARTIALLY_INVOICED"
    assert Decimal(split["invoiced_amount_to_date"]) * 2 == Decimal(split["total_amount"])
    assert pos["PO-2026-1004"]["status"] == "CLOSED"
    assert pos["PO-2026-1004"]["remaining_amount"] == "0.00"
    assert pos["PO-2026-1006"]["vendor"]["status"] == "SUSPENDED"


def test_po_filters_and_lookup(client):
    assert len(client.get("/api/pos", params={"status": "OPEN"}).json()) == 6
    assert client.get("/api/pos/PO-2026-1003").json()["total_amount"] == "840000.00"
    assert client.get("/api/pos/PO-9999").status_code == 404


def test_reset_is_idempotent(client):
    first = client.post("/api/reset-demo").json()
    second = client.post("/api/reset-demo").json()
    assert first == second
    assert first["counts"]["vendors"] == 5


def test_to_money_rejects_float():
    assert to_money("1,234.565") == Decimal("1234.57")
    with pytest.raises(TypeError):
        to_money(0.1)

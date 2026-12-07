import sys
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "services" / "api"))

from database import Base, get_db
# Prevent app import from initializing the user's local game database.
with patch.object(Base.metadata, "create_all"):
    from main import app
from models import AutomationRule, Inventory, Operation, Store


client = TestClient(app)
test_session_factory = None


@pytest.fixture(autouse=True)
def clean_database(tmp_path):
    global test_session_factory
    test_engine = create_engine(
        f"sqlite:///{tmp_path / 'test.db'}",
        connect_args={"check_same_thread": False},
    )
    test_session_factory = sessionmaker(autocommit=False, autoflush=False, bind=test_engine)
    Base.metadata.create_all(bind=test_engine)

    def override_get_db():
        db = test_session_factory()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    yield
    app.dependency_overrides.pop(get_db, None)
    Base.metadata.drop_all(bind=test_engine)
    test_engine.dispose()
    test_session_factory = None


def open_test_session():
    assert test_session_factory is not None
    return test_session_factory()


def first_inventory():
    response = client.get("/api/inventory")
    assert response.status_code == 200
    return response.json()[0]


def test_initial_state_has_opening_cash_inventory_and_balanced_reconciliation():
    state = client.get("/api/state").json()
    inventory = client.get("/api/inventory").json()
    summary = client.get("/api/summary").json()

    assert state["day"] == 1
    assert state["stage"] == "kiosk"
    assert state["store_cash"] == 50_000
    assert len(inventory) == 4
    assert summary["reconciliation"]["balanced"] is True
    assert summary["stock_reconciliation"]["balanced"] is True


def test_automation_unlocks_only_after_store_stage():
    state = client.get("/api/state").json()
    rule = client.get("/api/automation").json()[0]
    response = client.put("/api/automation", json={
        "store_id": state["stores"][0]["id"], "enabled": True,
        "threshold": 5, "target_quantity": 15,
    })

    assert rule["enabled"] is False
    assert state["progression"]["capabilities"]["automation"] is False
    assert response.status_code == 409


def test_progression_opens_stores_and_internal_transfer_reconciles():
    client.get("/api/state")
    db = open_test_session()
    store = db.query(Store).first()
    store.cash += 12_000
    db.add_all([
        Operation(
            day=1, type="SALE", store_id=store.id, items=[], cash_delta=1_200,
            stock_delta={}, explanation="Unlock store stage for test.",
        )
        for _ in range(10)
    ])
    db.commit()
    db.close()

    opened = client.post("/api/stores", json={
        "source_store_id": 1, "name": "Магазин у парка", "district": "Север",
    })
    assert opened.status_code == 200
    state = client.get("/api/state").json()
    assert state["stage"] == "store"
    assert len(state["stores"]) == 2
    assert len([item for item in client.get("/api/inventory?store_id=2").json()]) == 8

    transferred = client.post("/api/transfer", json={
        "source_store_id": 1, "destination_store_id": 2, "amount": 5_000,
    })
    summary = client.get("/api/summary").json()
    assert transferred.status_code == 200
    assert summary["store_cash"] == 47_000
    assert summary["other_expenses"] == 15_000
    assert summary["reconciliation"]["balanced"] is True
    assert summary["stock_reconciliation"]["balanced"] is True


def test_delivery_debits_exact_cost_and_adds_stock():
    item = first_inventory()
    before_cash = client.get("/api/state").json()["store_cash"]
    response = client.post("/api/delivery", json={
        "store_id": item["store_id"],
        "items": [{"product_id": item["product_id"], "quantity": 3}],
    })

    assert response.status_code == 200
    assert response.json()["cash_delta"] == -3 * item["unit_cost"]
    after_item = next(row for row in client.get("/api/inventory").json() if row["product_id"] == item["product_id"])
    assert after_item["quantity"] == item["quantity"] + 3
    assert response.json()["store_cash"] == before_cash - 3 * item["unit_cost"]
    assert client.get("/api/summary").json()["reconciliation"]["balanced"] is True


def test_delivery_shortfall_is_exact_logged_and_does_not_change_stock():
    item = first_inventory()
    quantity = 50_000 // item["unit_cost"] + 1
    expected_shortfall = quantity * item["unit_cost"] - 50_000
    response = client.post("/api/delivery", json={
        "store_id": item["store_id"],
        "items": [{"product_id": item["product_id"], "quantity": quantity}],
    })

    assert response.status_code == 409
    assert response.json()["detail"]["shortfall"] == expected_shortfall
    after = next(row for row in client.get("/api/inventory").json() if row["product_id"] == item["product_id"])
    assert after["quantity"] == item["quantity"]
    blocked = client.get("/api/operations?operation_type=DELIVERY").json()[0]
    assert blocked["cash_delta"] == 0
    assert "нехватка" in blocked["explanation"]


def test_sale_partially_fulfills_without_overselling_and_reconciles():
    item = first_inventory()
    requested = item["quantity"] + 4
    response = client.post("/api/sale", json={
        "store_id": item["store_id"],
        "items": [{"product_id": item["product_id"], "quantity": requested}],
    })

    assert response.status_code == 200
    assert response.json()["cash_delta"] == item["quantity"] * item["retail_price"]
    after = next(row for row in client.get("/api/inventory").json() if row["product_id"] == item["product_id"])
    assert after["quantity"] == 0
    operation = client.get("/api/operations?operation_type=SALE").json()[0]
    assert operation["items"][0]["quantity"] == item["quantity"]
    assert operation["items"][0]["unfulfilled_quantity"] == 4
    summary = client.get("/api/summary").json()
    assert summary["reconciliation"]["balanced"] is True
    assert summary["stock_reconciliation"]["balanced"] is True


def test_owner_withdrawal_is_not_revenue_or_operating_expense():
    store = client.get("/api/state").json()["stores"][0]
    response = client.post("/api/withdrawal", json={"store_id": store["id"], "amount": 2_500})
    summary = client.get("/api/summary").json()
    state = client.get("/api/state").json()

    assert response.status_code == 200
    assert state["store_cash"] == 47_500
    assert state["owner_withdrawn_total"] == 2_500
    assert summary["revenue"] == 0
    assert summary["other_expenses"] == 0
    assert summary["reconciliation"]["balanced"] is True


def test_batch_simulation_records_operations_and_cash_stock_reconcile():
    response = client.post("/api/simulation", json={"days": 5})

    assert response.status_code == 200
    assert response.json()["state"]["day"] == 6
    assert response.json()["operations_created"] > 0
    assert response.json()["state"]["customer_count"] == response.json()["customers"]
    summary = client.get("/api/summary").json()
    assert summary["reconciliation"]["balanced"] is True
    assert summary["stock_reconciliation"]["balanced"] is True
    assert summary["revenue"] > 0


def test_cash_flow_and_net_result_distinguish_cost_of_opening_stock():
    response = client.post("/api/simulation", json={"days": 5})
    summary = client.get("/api/summary").json()

    assert response.status_code == 200
    assert summary["supply_spend"] == 0
    assert summary["store_cash"] == 50_000 + summary["revenue"]
    assert summary["net_result"] == summary["revenue"] - summary["cogs"]
    assert summary["cogs"] > 0
    assert summary["reconciliation"]["balanced"] is True


def test_automation_logs_low_cash_skips_without_mutation():
    client.get("/api/state")
    db = open_test_session()
    store = db.query(Store).first()
    store.cash = 0
    store.opening_cash = 50_000
    db.add_all([
        Operation(
            day=1, type="SALE", store_id=store.id, items=[], cash_delta=1_200,
            stock_delta={}, explanation="Unlock automation for test.",
        )
        for _ in range(10)
    ])
    db.add(Operation(
        day=1, type="OTHER_EXPENSE", store_id=store.id, items=[], cash_delta=-62_000,
        stock_delta={}, explanation="Set test cash to zero.",
    ))
    rule = db.query(AutomationRule).filter(AutomationRule.store_id == store.id).first()
    rule.enabled = True
    for row in db.query(Inventory).filter(Inventory.store_id == store.id).all():
        row.quantity = 0
        row.opening_quantity = 0
    db.commit()
    db.close()

    response = client.post("/api/simulation", json={"days": 5})

    assert response.status_code == 200
    skipped = client.get("/api/operations?operation_type=AUTO_RESTOCK").json()
    assert skipped
    assert all(operation["cash_delta"] == 0 for operation in skipped)
    assert any("не хватает" in operation["explanation"] for operation in skipped)
    summary = client.get("/api/summary").json()
    assert summary["reconciliation"]["balanced"] is True
    assert summary["stock_reconciliation"]["balanced"] is True


def test_adaptation_uses_sales_history_and_reset_does_not_delete_history():
    client.post("/api/simulation", json={"days": 5})
    operations_before = client.get("/api/operations").json()
    response = client.post("/api/adaptation", json={"action": "recalculate"})
    assert response.status_code == 200
    assert response.json()["sales_signals"]
    assert client.get("/api/operations").json() == operations_before
    assert client.get("/api/state").json()["adaptation"]["latest"] is not None

    reset = client.post("/api/adaptation/reset")
    state = client.get("/api/state").json()
    assert reset.status_code == 200
    assert all(item["value"] == 1.0 for item in state["adaptation"]["multipliers"])
    assert state["adaptation"]["latest"] is None
    assert client.get("/api/operations").json() == operations_before


def test_full_reset_restores_initial_game_and_clears_history():
    client.post("/api/simulation", json={"days": 5})
    client.post("/api/adaptation", json={"action": "recalculate"})

    response = client.post("/api/reset")
    state = client.get("/api/state").json()

    assert response.status_code == 200
    assert state["day"] == 1
    assert state["store_cash"] == 50_000
    assert state["customer_count"] == 0
    assert len(state["stores"]) == 1
    assert client.get("/api/operations").json() == []
    assert client.get("/api/summary").json()["stock_reconciliation"]["balanced"] is True


def test_invalid_simulation_length_is_rejected():
    response = client.post("/api/simulation", json={"days": 7})
    assert response.status_code == 422


def test_invalid_ids_quantities_and_oversized_delivery_batch_are_rejected():
    assert client.post("/api/sale", json={
        "store_id": 0, "items": [{"product_id": 1, "quantity": 1}],
    }).status_code == 422
    assert client.post("/api/delivery", json={
        "store_id": 1, "items": [{"product_id": 1, "quantity": 0}],
    }).status_code == 422
    assert client.post("/api/delivery", json={
        "store_id": 1,
        "items": [{"product_id": 1, "quantity": 1}] * 101,
    }).status_code == 422


def test_cross_origin_request_cannot_reset_game_state():
    client.post("/api/simulation", json={"days": 5})

    response = client.post(
        "/api/reset",
        headers={
            "Origin": "https://attacker.example",
            "Sec-Fetch-Site": "cross-site",
        },
    )

    assert response.status_code == 403
    assert client.get("/api/state").json()["day"] == 6

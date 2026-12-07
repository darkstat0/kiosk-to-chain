import random
from typing import Literal, Optional

from fastapi import Depends, FastAPI, HTTPException, Query, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from database import Base, engine, get_db
from models import AdaptationSnapshot, AutomationRule, CustomerVisit, GameState, Inventory, Operation, Product, Store

Base.metadata.create_all(bind=engine)

app = FastAPI(title="Kiosk2Chain API", version="2.0.0")
ALLOWED_BROWSER_ORIGINS = [
    "http://localhost:5173",
    "http://127.0.0.1:5173",
    "http://localhost:8000",
    "http://127.0.0.1:8000",
]
app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_BROWSER_ORIGINS,
    allow_credentials=False,
    allow_methods=["GET", "POST", "PUT"],
    allow_headers=["Content-Type"],
)


@app.middleware("http")
async def protect_state_changes_from_cross_site_requests(request: Request, call_next) -> Response:
    if request.method in {"POST", "PUT", "PATCH", "DELETE"}:
        origin = request.headers.get("origin")
        fetch_site = request.headers.get("sec-fetch-site")
        if (origin is not None and origin not in ALLOWED_BROWSER_ORIGINS) or fetch_site == "cross-site":
            return JSONResponse(status_code=403, content={"detail": "Cross-origin state changes are not allowed"})
    return await call_next(request)


PRODUCT_SEED = [
    ("DRK-001", "Вода 0,5 л", "Напитки", 18, 45, 1.35),
    ("DRK-002", "Кофе в банке", "Напитки", 52, 110, 0.9),
    ("SNK-001", "Шоколадный батончик", "Снэки", 35, 75, 1.4),
    ("SNK-002", "Чипсы", "Снэки", 48, 99, 1.15),
    ("FOO-001", "Жвачка", "Кондитерские", 12, 30, 0.8),
    ("FOO-002", "Печенье", "Кондитерские", 42, 89, 0.75),
    ("HOM-001", "Салфетки", "Товары в дорогу", 24, 55, 0.65),
    ("HOM-002", "Батарейки", "Товары в дорогу", 75, 149, 0.45),
    ("DRK-003", "Сок", "Напитки", 31, 69, 0.85),
    ("SNK-003", "Ореховая смесь", "Снэки", 62, 129, 0.7),
    ("FOO-003", "Мятные конфеты", "Кондитерские", 20, 49, 0.9),
    ("HOM-003", "Зонт компактный", "Товары в дорогу", 240, 499, 0.25),
]
STAGE_NAMES = {"kiosk": "Ларёк", "store": "Магазин", "chain": "Торговая сеть"}
STAGE_LIMITS = {"kiosk": 4, "store": 8, "chain": len(PRODUCT_SEED)}


class ItemRequest(BaseModel):
    product_id: int = Field(gt=0)
    quantity: int = Field(gt=0, le=10000)


class DeliveryRequest(BaseModel):
    store_id: int = Field(gt=0)
    items: list[ItemRequest] = Field(min_length=1, max_length=100)


class SaleRequest(DeliveryRequest):
    pass


class WithdrawalRequest(BaseModel):
    store_id: int = Field(gt=0)
    amount: int = Field(gt=0, le=1_000_000_000)


class SimulationRequest(BaseModel):
    days: Literal[5, 10, 30]


class AutomationUpdate(BaseModel):
    store_id: int = Field(gt=0)
    enabled: bool
    threshold: int = Field(ge=0, le=10000)
    target_quantity: int = Field(ge=1, le=10000)


class AdaptationUpdate(BaseModel):
    action: Literal["recalculate"]


class StoreOpenRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    source_store_id: int = Field(gt=0)
    name: str = Field(min_length=1, max_length=80)
    district: str = Field(min_length=1, max_length=80)


class TransferRequest(BaseModel):
    source_store_id: int = Field(gt=0)
    destination_store_id: int = Field(gt=0)
    amount: int = Field(gt=0, le=1_000_000_000)


def current_day(db: Session) -> int:
    state = db.query(GameState).filter(GameState.id == 1).first()
    if state is None:
        state = GameState(id=1, day=1)
        db.add(state)
        db.flush()
    return state.day


def get_progression(db: Session) -> dict:
    sales = db.query(Operation).filter(Operation.type == "SALE", Operation.cash_delta > 0).all()
    revenue = sum(op.cash_delta for op in sales)
    operation_count = db.query(Operation).count()
    active_stores = db.query(Store).filter(Store.active.is_(True)).count()
    if revenue >= 100_000 and active_stores >= 2:
        stage = "chain"
    elif revenue >= 12_000 and operation_count >= 10:
        stage = "store"
    else:
        stage = "kiosk"

    next_stage = None
    if stage == "kiosk":
        next_stage = {
            "name": STAGE_NAMES["store"],
            "revenue_required": 12_000,
            "operations_required": 10,
            "revenue_progress": min(revenue, 12_000),
            "operations_progress": min(operation_count, 10),
            "description": "Выручка 12 000 ₽ и 10 завершённых операций",
        }
    elif stage == "store":
        next_stage = {
            "name": STAGE_NAMES["chain"],
            "revenue_required": 100_000,
            "stores_required": 2,
            "revenue_progress": min(revenue, 100_000),
            "stores_progress": min(active_stores, 2),
            "description": "Выручка 100 000 ₽ и не менее 2 точек",
        }
    capabilities = {
        "sku_limit": STAGE_LIMITS[stage],
        "bulk_restock": stage in ("store", "chain"),
        "multiple_locations": stage in ("store", "chain"),
        "automation": stage in ("store", "chain"),
    }
    return {
        "stage": stage,
        "stage_name": STAGE_NAMES[stage],
        "revenue": revenue,
        "completed_operations": operation_count,
        "active_stores": active_stores,
        "next_stage": next_stage,
        "capabilities": capabilities,
    }


def sync_unlocked_inventory(db: Session) -> None:
    progression = get_progression(db)
    limit = progression["capabilities"]["sku_limit"]
    products = db.query(Product).order_by(Product.id).limit(limit).all()
    stores = db.query(Store).filter(Store.active.is_(True)).all()
    for store in stores:
        store.stage = progression["stage"]
        existing_ids = {
            row.product_id
            for row in db.query(Inventory).filter(Inventory.store_id == store.id).all()
        }
        for product in products:
            if product.id not in existing_ids:
                db.add(Inventory(store_id=store.id, product_id=product.id, quantity=0, opening_quantity=0))
    db.flush()


def ensure_initial_state(db: Session) -> GameState:
    state = db.query(GameState).filter(GameState.id == 1).first()
    if state is not None:
        return state
    state = GameState(id=1, day=1)
    db.add(state)
    db.flush()
    for sku, name, category, cost, price, popularity in PRODUCT_SEED:
        db.add(Product(
            sku=sku, name=name, category=category, unit_cost=cost,
            retail_price=price, base_popularity=popularity, demand_multiplier=1.0,
        ))
    db.flush()
    store = Store(
        name="Уголок у метро", district="Центр", stage="kiosk",
        cash=50_000, opening_cash=50_000, created_day=1,
    )
    db.add(store)
    db.flush()
    for index, product in enumerate(db.query(Product).order_by(Product.id).limit(STAGE_LIMITS["kiosk"])):
        qty = (14, 11, 12, 9)[index]
        db.add(Inventory(
            store_id=store.id, product_id=product.id, quantity=qty, opening_quantity=qty,
            reorder_threshold=5, reorder_target=15,
        ))
    db.add(AutomationRule(store_id=store.id, enabled=False))
    db.commit()
    return state


def active_store(db: Session, store_id: int) -> Store:
    store = db.query(Store).filter(Store.id == store_id, Store.active.is_(True)).first()
    if store is None:
        raise HTTPException(status_code=404, detail="Точка не найдена")
    return store


def inventory_product(db: Session, store_id: int, product_id: int) -> tuple[Inventory, Product]:
    row = (
        db.query(Inventory, Product)
        .join(Product, Product.id == Inventory.product_id)
        .filter(Inventory.store_id == store_id, Inventory.product_id == product_id)
        .first()
    )
    if row is None:
        raise HTTPException(status_code=404, detail="Товар недоступен на этой точке")
    return row


def record_operation(
    db: Session,
    *,
    day: int,
    op_type: str,
    store_id: int,
    items: list,
    cash_delta: int,
    stock_delta: dict,
    explanation: str,
) -> Operation:
    operation = Operation(
        day=day,
        type=op_type,
        store_id=store_id,
        items=items,
        cash_delta=cash_delta,
        stock_delta=stock_delta,
        explanation=explanation,
    )
    db.add(operation)
    return operation


def serialize_operation(op: Operation, store: Optional[Store] = None) -> dict:
    return {
        "id": op.id,
        "day": op.day,
        "type": op.type,
        "store_id": op.store_id,
        "store_name": store.name if store else None,
        "items": op.items,
        "cash_delta": op.cash_delta,
        "stock_delta": op.stock_delta,
        "explanation": op.explanation,
        "created_at": op.created_at.isoformat() if op.created_at else None,
    }


def state_payload(db: Session) -> dict:
    ensure_initial_state(db)
    sync_unlocked_inventory(db)
    db.commit()
    stores = db.query(Store).filter(Store.active.is_(True)).order_by(Store.id).all()
    progression = get_progression(db)
    state = db.query(GameState).filter(GameState.id == 1).first()
    withdrawn = -sum(
        op.cash_delta for op in db.query(Operation).filter(Operation.type == "OWNER_WITHDRAWAL").all()
    )
    total_sales = sum(
        op.cash_delta for op in db.query(Operation).filter(Operation.type == "SALE").all()
    )
    latest = db.query(AdaptationSnapshot).order_by(AdaptationSnapshot.id.desc()).first()
    return {
        "day": state.day,
        "customer_count": db.query(CustomerVisit).count(),
        "stage": progression["stage"],
        "stage_name": progression["stage_name"],
        "progression": progression,
        "revenue": total_sales,
        "store_cash": sum(store.cash for store in stores),
        "owner_withdrawn_total": withdrawn,
        "stores": [
            {"id": store.id, "name": store.name, "district": store.district, "cash": store.cash, "stage": store.stage}
            for store in stores
        ],
        "adaptation": {
            "multipliers": [
                {"product_id": product.id, "sku": product.sku, "name": product.name, "value": product.demand_multiplier}
                for product in db.query(Product).order_by(Product.id).all()
            ],
            "latest": {
                "day": latest.day,
                "parameters": latest.parameters,
                "sales_signals": latest.sales_signals,
                "explanation": latest.explanation,
            } if latest else None,
        },
    }


def maybe_progression_operation(db: Session, previous_stage: str, day: int, store_id: int) -> None:
    now = get_progression(db)
    if now["stage"] != previous_stage:
        record_operation(
            db, day=day, op_type="PROGRESSION", store_id=store_id, items=[], cash_delta=0,
            stock_delta={}, explanation=f"Открыт этап «{now['stage_name']}». Доступно SKU: {now['capabilities']['sku_limit']}.",
        )
        sync_unlocked_inventory(db)


def run_auto_restock(db: Session, store: Store, day: int) -> int:
    if not get_progression(db)["capabilities"]["automation"]:
        return 0
    rule = db.query(AutomationRule).filter(AutomationRule.store_id == store.id).first()
    if rule is None or not rule.enabled:
        return 0
    inventory = (
        db.query(Inventory, Product)
        .join(Product, Product.id == Inventory.product_id)
        .filter(Inventory.store_id == store.id)
        .order_by(Product.id)
        .all()
    )
    triggers = 0
    for row, product in inventory:
        if row.quantity > row.reorder_threshold:
            continue
        triggers += 1
        requested = max(0, row.reorder_target - row.quantity)
        cost = requested * product.unit_cost
        item = {
            "product_id": product.id, "sku": product.sku, "name": product.name,
            "requested_quantity": requested, "quantity": requested if store.cash >= cost else 0,
            "unit_cost": product.unit_cost, "unit_price": product.retail_price,
        }
        if store.cash < cost:
            shortfall = cost - store.cash
            record_operation(
                db, day=day, op_type="AUTO_RESTOCK", store_id=store.id, items=[item],
                cash_delta=0, stock_delta={},
                explanation=f"Автопополнение пропущено: нужно {cost} ₽, в кассе {store.cash} ₽, не хватает {shortfall} ₽.",
            )
            continue
        row.quantity += requested
        store.cash -= cost
        record_operation(
            db, day=day, op_type="AUTO_RESTOCK", store_id=store.id, items=[item],
            cash_delta=-cost, stock_delta={str(product.id): requested},
            explanation=f"Автопополнение: остаток был не выше {row.reorder_threshold}; заказано до целевого остатка {row.reorder_target} шт.",
        )
    return triggers


@app.get("/api/health")
def health():
    return {"status": "ok", "app": "Kiosk2Chain"}


@app.get("/api/state")
def get_state(db: Session = Depends(get_db)):
    return state_payload(db)


@app.get("/api/inventory")
def get_inventory(
    store_id: Optional[int] = Query(default=None, ge=1),
    search: str = Query(default="", max_length=120),
    low_stock: bool = False,
    db: Session = Depends(get_db),
):
    ensure_initial_state(db)
    sync_unlocked_inventory(db)
    query = db.query(Inventory, Product, Store).join(Product).join(Store)
    query = query.filter(Store.active.is_(True))
    if store_id is not None:
        query = query.filter(Inventory.store_id == store_id)
    if search.strip():
        term = f"%{search.strip().lower()}%"
        query = query.filter(
            (Product.name.ilike(term)) | (Product.sku.ilike(term)) | (Product.category.ilike(term))
        )
    rows = query.order_by(Store.id, Product.name).all()
    return [
        {
            "store_id": store.id, "store_name": store.name,
            "product_id": product.id, "sku": product.sku, "name": product.name,
            "category": product.category, "unit_cost": product.unit_cost,
            "retail_price": product.retail_price, "quantity": inventory.quantity,
            "reorder_threshold": inventory.reorder_threshold,
            "reorder_target": inventory.reorder_target,
            "low_stock": inventory.quantity <= inventory.reorder_threshold,
            "demand_multiplier": product.demand_multiplier,
        }
        for inventory, product, store in rows
        if not low_stock or inventory.quantity <= inventory.reorder_threshold
    ]


@app.post("/api/delivery")
def create_delivery(payload: DeliveryRequest, db: Session = Depends(get_db)):
    ensure_initial_state(db)
    store = active_store(db, payload.store_id)
    if not get_progression(db)["capabilities"]["bulk_restock"] and len({item.product_id for item in payload.items}) > 1:
        raise HTTPException(status_code=409, detail="Пакетная поставка нескольких SKU откроется на этапе «Магазин»")
    day = current_day(db)
    previous_stage = get_progression(db)["stage"]
    breakdown, total, deltas = [], 0, {}
    for requested in payload.items:
        row, product = inventory_product(db, store.id, requested.product_id)
        cost = requested.quantity * product.unit_cost
        total += cost
        deltas[str(product.id)] = deltas.get(str(product.id), 0) + requested.quantity
        breakdown.append({
            "product_id": product.id, "sku": product.sku, "name": product.name,
            "requested_quantity": requested.quantity, "quantity": requested.quantity,
            "unit_cost": product.unit_cost, "unit_price": product.retail_price,
        })
    if store.cash < total:
        shortfall = total - store.cash
        operation = record_operation(
            db, day=day, op_type="DELIVERY", store_id=store.id, items=[
                {**item, "quantity": 0} for item in breakdown
            ], cash_delta=0, stock_delta={},
            explanation=f"Поставка заблокирована: заказ стоит {total} ₽, в кассе {store.cash} ₽, точная нехватка — {shortfall} ₽. Остатки не изменены.",
        )
        db.commit()
        db.refresh(operation)
        raise HTTPException(status_code=409, detail={
            "message": f"Недостаточно денег: не хватает {shortfall} ₽. Поставка заблокирована, остатки не изменены.",
            "shortfall": shortfall, "operation_id": operation.id,
        })
    for requested in payload.items:
        row, product = inventory_product(db, store.id, requested.product_id)
        row.quantity += requested.quantity
    store.cash -= total
    record_operation(
        db, day=day, op_type="DELIVERY", store_id=store.id, items=breakdown,
        cash_delta=-total, stock_delta=deltas,
        explanation=f"Поставка оплачена из кассы: −{total} ₽; на склад поступило {sum(deltas.values())} шт.",
    )
    maybe_progression_operation(db, previous_stage, day, store.id)
    db.commit()
    return {"message": "Поставка принята", "cash_delta": -total, "stock_delta": deltas, "store_cash": store.cash}


@app.post("/api/sale")
def create_sale(payload: SaleRequest, db: Session = Depends(get_db)):
    ensure_initial_state(db)
    store = active_store(db, payload.store_id)
    day = current_day(db)
    previous_stage = get_progression(db)["stage"]
    breakdown, deltas, total = [], {}, 0
    for requested in payload.items:
        row, product = inventory_product(db, store.id, requested.product_id)
        sold = min(requested.quantity, row.quantity)
        breakdown.append({
            "product_id": product.id, "sku": product.sku, "name": product.name,
            "requested_quantity": requested.quantity, "quantity": sold,
            "unfulfilled_quantity": requested.quantity - sold,
            "unit_cost": product.unit_cost, "unit_price": product.retail_price,
        })
        if sold:
            deltas[str(product.id)] = deltas.get(str(product.id), 0) - sold
            total += sold * product.retail_price
            row.quantity -= sold
    fulfilled = sum(item["quantity"] for item in breakdown)
    if fulfilled == 0:
        explanation = "Продажа заблокирована: запрошенного товара нет в наличии; касса и остатки не изменены."
        operation = record_operation(
            db, day=day, op_type="SALE", store_id=store.id,
            items=breakdown, cash_delta=0, stock_delta={}, explanation=explanation,
        )
        db.commit()
        db.refresh(operation)
        raise HTTPException(status_code=409, detail={
            "message": explanation, "operation_id": operation.id,
        })
    store.cash += total
    short = sum(item["unfulfilled_quantity"] for item in breakdown)
    explanation = f"Продано {fulfilled} шт.; касса увеличилась на {total} ₽."
    if short:
        explanation += f" Частично выполнено: {short} шт. не продано из-за нехватки остатка."
    record_operation(
        db, day=day, op_type="SALE", store_id=store.id, items=breakdown,
        cash_delta=total, stock_delta=deltas, explanation=explanation,
    )
    maybe_progression_operation(db, previous_stage, day, store.id)
    db.commit()
    return {"message": explanation, "cash_delta": total, "stock_delta": deltas, "store_cash": store.cash}


@app.post("/api/withdrawal")
def withdraw_owner_money(payload: WithdrawalRequest, db: Session = Depends(get_db)):
    ensure_initial_state(db)
    store = active_store(db, payload.store_id)
    day = current_day(db)
    if payload.amount > store.cash:
        shortfall = payload.amount - store.cash
        operation = record_operation(
            db, day=day, op_type="OWNER_WITHDRAWAL", store_id=store.id, items=[],
            cash_delta=0, stock_delta={},
            explanation=f"Вывод заблокирован: запрос {payload.amount} ₽, в кассе {store.cash} ₽, не хватает {shortfall} ₽.",
        )
        db.commit()
        db.refresh(operation)
        raise HTTPException(status_code=409, detail={
            "message": f"Недостаточно средств в кассе: не хватает {shortfall} ₽.",
            "shortfall": shortfall, "operation_id": operation.id,
        })
    store.cash -= payload.amount
    record_operation(
        db, day=day, op_type="OWNER_WITHDRAWAL", store_id=store.id,
        items=[], cash_delta=-payload.amount, stock_delta={},
        explanation=f"Владелец вывел {payload.amount} ₽. Сумма не считается выручкой или расходом бизнеса.",
    )
    db.commit()
    return {"message": "Деньги выведены отдельно от выручки", "store_cash": store.cash}


@app.post("/api/transfer")
def transfer_cash(payload: TransferRequest, db: Session = Depends(get_db)):
    ensure_initial_state(db)
    source = active_store(db, payload.source_store_id)
    destination = active_store(db, payload.destination_store_id)
    if source.id == destination.id:
        raise HTTPException(status_code=422, detail="Выберите две разные точки")
    if source.cash < payload.amount:
        raise HTTPException(status_code=409, detail={
            "message": f"В кассе источника не хватает {payload.amount - source.cash} ₽.",
            "shortfall": payload.amount - source.cash,
        })
    day = current_day(db)
    source.cash -= payload.amount
    destination.cash += payload.amount
    record_operation(
        db, day=day, op_type="TRANSFER", store_id=source.id, items=[],
        cash_delta=-payload.amount, stock_delta={},
        explanation=f"Перевод {payload.amount} ₽ в точку «{destination.name}».",
    )
    record_operation(
        db, day=day, op_type="TRANSFER", store_id=destination.id, items=[],
        cash_delta=payload.amount, stock_delta={},
        explanation=f"Получен перевод {payload.amount} ₽ из точки «{source.name}».",
    )
    db.commit()
    return {"message": "Внутренний перевод выполнен", "source_cash": source.cash, "destination_cash": destination.cash}


@app.post("/api/stores")
def open_store(payload: StoreOpenRequest, db: Session = Depends(get_db)):
    ensure_initial_state(db)
    source = active_store(db, payload.source_store_id)
    progression = get_progression(db)
    if progression["stage"] == "kiosk":
        raise HTTPException(status_code=409, detail="Сначала выполните требования этапа «Магазин»")
    opening_cost = 15_000
    if source.cash < opening_cost:
        raise HTTPException(status_code=409, detail={
            "message": f"Открытие точки стоит {opening_cost} ₽; не хватает {opening_cost - source.cash} ₽.",
            "shortfall": opening_cost - source.cash,
        })
    day = current_day(db)
    source.cash -= opening_cost
    store = Store(
        name=payload.name.strip(), district=payload.district.strip(),
        stage=progression["stage"], cash=0, opening_cash=0, created_day=day,
    )
    db.add(store)
    db.flush()
    db.add(AutomationRule(store_id=store.id, enabled=True))
    record_operation(
        db, day=day, op_type="OTHER_EXPENSE", store_id=source.id, items=[],
        cash_delta=-opening_cost, stock_delta={},
        explanation=f"Открытие точки «{store.name}»: комиссия и запуск {opening_cost} ₽.",
    )
    sync_unlocked_inventory(db)
    maybe_progression_operation(db, progression["stage"], day, store.id)
    db.commit()
    return {"message": "Новая точка открыта", "store_id": store.id, "store_cash": store.cash}


@app.post("/api/simulation")
def simulate(payload: SimulationRequest, db: Session = Depends(get_db)):
    ensure_initial_state(db)
    sync_unlocked_inventory(db)
    state = db.query(GameState).filter(GameState.id == 1).first()
    rng = random.Random()
    created_before = db.query(Operation).count()
    customers = 0
    for _ in range(payload.days):
        state.day += 1
        previous_stage = get_progression(db)["stage"]
        for store in db.query(Store).filter(Store.active.is_(True)).order_by(Store.id).all():
            rows = (
                db.query(Inventory, Product)
                .join(Product, Product.id == Inventory.product_id)
                .filter(Inventory.store_id == store.id)
                .all()
            )
            visits = rng.randint(5, 10)
            customers += visits
            for _visit in range(visits):
                choices = [pair for pair in rows if pair[0].quantity > 0]
                if not choices:
                    db.add(CustomerVisit(store_id=store.id, day=state.day))
                    continue
                weights = [max(0.01, product.base_popularity * product.demand_multiplier) for _, product in choices]
                row, product = rng.choices(choices, weights=weights, k=1)[0]
                requested = rng.choices((1, 2, 3), weights=(0.72, 0.23, 0.05), k=1)[0]
                sold = min(requested, row.quantity)
                row.quantity -= sold
                revenue = sold * product.retail_price
                store.cash += revenue
                explanation = f"Покупка клиента: продано {sold} шт.; касса +{revenue} ₽."
                if sold < requested:
                    explanation += f" {requested - sold} шт. не хватило."
                operation = record_operation(
                    db, day=state.day, op_type="SALE", store_id=store.id,
                    items=[{
                        "product_id": product.id, "sku": product.sku, "name": product.name,
                        "requested_quantity": requested, "quantity": sold,
                        "unfulfilled_quantity": requested - sold,
                        "unit_cost": product.unit_cost, "unit_price": product.retail_price,
                    }],
                    cash_delta=revenue, stock_delta={str(product.id): -sold}, explanation=explanation,
                )
                db.flush()
                db.add(CustomerVisit(
                    store_id=store.id, day=state.day, operation_id=operation.id,
                    product_id=product.id, quantity=sold, spend=revenue,
                ))
            run_auto_restock(db, store, state.day)
        maybe_progression_operation(db, previous_stage, state.day, 1)
        sync_unlocked_inventory(db)
    db.commit()
    return {
        "days_simulated": payload.days,
        "customers": customers,
        "operations_created": db.query(Operation).count() - created_before,
        "state": state_payload(db),
    }


@app.get("/api/automation")
def get_automation(store_id: Optional[int] = Query(default=None, ge=1), db: Session = Depends(get_db)):
    ensure_initial_state(db)
    query = db.query(AutomationRule, Store).join(Store)
    if store_id is not None:
        query = query.filter(Store.id == store_id)
    result = []
    for rule, store in query.order_by(Store.id).all():
        settings = db.query(Inventory).filter(Inventory.store_id == store.id).first()
        result.append({
            "store_id": store.id, "store_name": store.name,
            "enabled": rule.enabled,
            "threshold": settings.reorder_threshold if settings else 5,
            "target_quantity": settings.reorder_target if settings else 15,
            "description": "Если остаток ≤ порога, пополнить до целевого уровня, только если хватает кассы.",
        })
    return result


@app.put("/api/automation")
def update_automation(payload: AutomationUpdate, db: Session = Depends(get_db)):
    ensure_initial_state(db)
    if payload.target_quantity <= payload.threshold:
        raise HTTPException(status_code=422, detail="Целевой запас должен быть больше порога срабатывания")
    if not get_progression(db)["capabilities"]["automation"]:
        raise HTTPException(status_code=409, detail="Автоматическое пополнение откроется на этапе «Магазин»")
    store = active_store(db, payload.store_id)
    rule = db.query(AutomationRule).filter(AutomationRule.store_id == store.id).first()
    if rule is None:
        rule = AutomationRule(store_id=store.id, enabled=payload.enabled)
        db.add(rule)
    else:
        rule.enabled = payload.enabled
    rows = db.query(Inventory).filter(Inventory.store_id == store.id).all()
    for row in rows:
        row.reorder_threshold = payload.threshold
        row.reorder_target = payload.target_quantity
    db.commit()
    return {"store_id": store.id, "enabled": rule.enabled, "threshold": payload.threshold, "target_quantity": payload.target_quantity}


@app.get("/api/operations")
def get_operations(
    store_id: Optional[int] = Query(default=None, ge=1),
    operation_type: Optional[str] = Query(default=None, max_length=32),
    from_day: Optional[int] = Query(default=None, ge=1),
    to_day: Optional[int] = Query(default=None, ge=1),
    search: str = Query(default="", max_length=120),
    limit: int = Query(default=500, ge=1, le=5000),
    db: Session = Depends(get_db),
):
    ensure_initial_state(db)
    query = db.query(Operation, Store).join(Store)
    if store_id is not None:
        query = query.filter(Operation.store_id == store_id)
    if operation_type:
        query = query.filter(Operation.type == operation_type)
    if from_day is not None:
        query = query.filter(Operation.day >= from_day)
    if to_day is not None:
        query = query.filter(Operation.day <= to_day)
    rows = query.order_by(Operation.id.desc()).limit(limit).all()
    term = search.strip().lower()
    if term:
        rows = [
            (operation, store) for operation, store in rows
            if term in operation.explanation.lower()
            or term in str(operation.items).lower()
            or term in store.name.lower()
        ]
    return [serialize_operation(operation, store) for operation, store in rows]


@app.get("/api/summary")
def get_summary(
    from_day: Optional[int] = Query(default=None, ge=1),
    to_day: Optional[int] = Query(default=None, ge=1),
    db: Session = Depends(get_db),
):
    ensure_initial_state(db)
    operations = db.query(Operation).all()
    all_stores = db.query(Store).filter(Store.active.is_(True)).all()
    included = [
        operation for operation in operations
        if (from_day is None or operation.day >= from_day)
        and (to_day is None or operation.day <= to_day)
    ]
    revenue = sum(op.cash_delta for op in included if op.type == "SALE")
    cogs = sum(
        item.get("quantity", 0) * item.get("unit_cost", 0)
        for op in included if op.type == "SALE"
        for item in (op.items or [])
    )
    supply_spend = -sum(
        op.cash_delta for op in included if op.type in ("DELIVERY", "AUTO_RESTOCK")
    )
    other_expenses = -sum(op.cash_delta for op in included if op.type == "OTHER_EXPENSE")
    period_withdrawals = -sum(op.cash_delta for op in included if op.type == "OWNER_WITHDRAWAL")
    withdrawn_total = -sum(op.cash_delta for op in operations if op.type == "OWNER_WITHDRAWAL")
    opening_cash = sum(store.opening_cash for store in all_stores)
    current_cash = sum(store.cash for store in all_stores)
    all_cash_deltas = sum(op.cash_delta for op in operations)
    reconciliation_delta = opening_cash + all_cash_deltas - current_cash
    inventories = db.query(Inventory).all()
    stock_rows = []
    for row in inventories:
        operation_delta = sum(
            (operation.stock_delta or {}).get(str(row.product_id), 0)
            for operation in operations if operation.store_id == row.store_id
        )
        stock_rows.append({
            "store_id": row.store_id,
            "product_id": row.product_id,
            "opening_quantity": row.opening_quantity,
            "operation_stock_delta": operation_delta,
            "calculated_quantity": row.opening_quantity + operation_delta,
            "actual_quantity": row.quantity,
            "difference": row.opening_quantity + operation_delta - row.quantity,
        })
    return {
        "from_day": from_day,
        "to_day": to_day,
        "revenue": revenue,
        "cogs": cogs,
        "supply_spend": supply_spend,
        "operating_expenses": 0,
        "other_expenses": other_expenses,
        "net_result": revenue - cogs - other_expenses,
        "store_cash": current_cash,
        "owner_withdrawn_period": period_withdrawals,
        "owner_withdrawn_total": withdrawn_total,
        "reconciliation": {
            "opening_cash": opening_cash,
            "operation_cash_deltas": all_cash_deltas,
            "calculated_cash": opening_cash + all_cash_deltas,
            "actual_cash": current_cash,
            "difference": reconciliation_delta,
            "balanced": reconciliation_delta == 0,
            "check": "Начальная касса + сумма всех дельт кассы операций = текущая касса",
        },
        "stock_reconciliation": {
            "balanced": all(row["difference"] == 0 for row in stock_rows),
            "opening_units": sum(row["opening_quantity"] for row in stock_rows),
            "net_operation_units": sum(row["operation_stock_delta"] for row in stock_rows),
            "calculated_units": sum(row["calculated_quantity"] for row in stock_rows),
            "actual_units": sum(row["actual_quantity"] for row in stock_rows),
            "check": "Начальные остатки + дельты запаса всех операций = фактический остаток по каждому SKU и точке",
            "rows": stock_rows,
        },
    }


@app.post("/api/adaptation")
def adapt_demand(payload: AdaptationUpdate, db: Session = Depends(get_db)):
    ensure_initial_state(db)
    if payload.action != "recalculate":
        raise HTTPException(status_code=422, detail="Поддерживается действие recalculate")
    products = db.query(Product).order_by(Product.id).all()
    sales = db.query(Operation).filter(Operation.type == "SALE").all()
    quantities = {product.id: 0 for product in products}
    for operation in sales:
        for item in operation.items or []:
            quantities[item["product_id"]] = quantities.get(item["product_id"], 0) + item.get("quantity", 0)
    total_days = max(1, current_day(db) - 1)
    velocities = {product.id: quantities[product.id] / total_days for product in products}
    max_velocity = max(velocities.values(), default=0)
    signals, parameters = [], []
    for product in products:
        velocity = velocities[product.id]
        multiplier = round(0.75 + 0.75 * velocity / max_velocity, 3) if max_velocity else 1.0
        multiplier = min(1.5, max(0.75, multiplier))
        product.demand_multiplier = multiplier
        signals.append({
            "product_id": product.id, "sku": product.sku, "name": product.name,
            "units_sold": quantities[product.id], "units_per_day": round(velocity, 3),
        })
        parameters.append({"product_id": product.id, "sku": product.sku, "multiplier": multiplier})
    snapshot = AdaptationSnapshot(
        day=current_day(db), parameters=parameters, sales_signals=signals,
        explanation="Коэффициент будущего спроса рассчитан по проданным единицам на игровой день; история продаж не изменялась.",
    )
    db.add(snapshot)
    db.commit()
    return {
        "day": snapshot.day, "parameters": parameters, "sales_signals": signals,
        "explanation": snapshot.explanation,
    }


@app.post("/api/adaptation/reset")
def reset_adaptation(db: Session = Depends(get_db)):
    ensure_initial_state(db)
    for product in db.query(Product).all():
        product.demand_multiplier = 1.0
    db.query(AdaptationSnapshot).delete()
    db.commit()
    return {"message": "Параметры адаптации сброшены; продажи и другие операции сохранены."}


@app.post("/api/reset")
def reset_game(db: Session = Depends(get_db)):
    for model in (AdaptationSnapshot, CustomerVisit, Operation, AutomationRule, Inventory, Product, Store, GameState):
        db.query(model).delete()
    db.commit()
    ensure_initial_state(db)
    return state_payload(db)

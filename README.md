# Kiosk2Chain

Kiosk2Chain is a Russian-language, local business simulation: start with a street kiosk (**Ларёк**), unlock a neighborhood store (**Магазин**), and grow into a retail chain (**Торговая сеть**). Manage product stock and cash, make sales and deliveries, simulate customer traffic, set automatic restock rules, and inspect the operation-by-operation accounting ledger.

The application is intended for local play and learning. It needs no account, cloud service, paid API key, or network connection to a third-party business API. Its accounting is a transparent game ledger, not tax or professional accounting software.

## Requirements

- Python 3.9 or newer
- Node.js 20 or newer with npm
- A modern browser

## Start the full application

From the repository root, run:

```bash
python3 start.py
```

The script creates a project-local `.venv` if needed, installs the backend dependencies, installs the frontend dependencies, and starts both services. Open:

- Game UI: <http://127.0.0.1:5173>
- API health: <http://127.0.0.1:8000/api/health>
- Interactive API documentation: <http://127.0.0.1:8000/docs>

Stop both services with `Ctrl+C`. The first run requires internet access to download Python/npm packages; after setup, the simulation itself runs locally.

### Start services manually

Backend, from the repository root:

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r services/api/requirements.txt
cd services/api
../../.venv/bin/python -m uvicorn main:app --host 127.0.0.1 --port 8000
```

Frontend, in a second terminal:

```bash
npm --prefix services/web install
npm --prefix services/web run dev -- --host 127.0.0.1 --port 5173
```

On Windows, use `.venv\Scripts\python.exe` instead of `.venv/bin/python`.

## Game loop and progression

The initial game has one central kiosk, 50,000 ₽ in its store cash, four unlocked SKUs, and a small opening inventory. Opening cash and opening stock are recorded as reconciliation baselines; they are not sales or deliveries.

| Stage | Unlock requirements | Capabilities |
|---|---|---|
| Ларёк | Starting stage | 4 SKUs, sales, deliveries, cash tracking |
| Магазин | At least 12,000 ₽ cumulative sales revenue and 10 recorded operations | Up to 8 SKUs, multiple locations, bulk stock management and automated restock |
| Торговая сеть | At least 100,000 ₽ cumulative sales revenue and at least 2 active locations | Up to 12 SKUs and chain-wide location management |

Stage requirements and progress are displayed on the dashboard. When the game reaches a stage, newly unlocked products appear in each active location's inventory. Opening an additional location costs 15,000 ₽, charged to the selected source location as an `OTHER_EXPENSE`; the new location starts with a zero balance. Use the internal transfer action to fund it. A transfer is recorded as a matched debit and credit and is not revenue or expense.

The batch control simulates 5, 10, or 30 game days across all active locations. Each anonymous customer visit is stored without personal data; each purchase, successful restock, skipped low-cash restock, and other monetary action is independently written to the ledger. A customer who finds no available product does not create a sale or change cash/stock.

## Data model and persistence

The FastAPI backend is authoritative. SQLAlchemy stores the game in `services/api/kiosk2chain.db` (created automatically on first use):

- `GameState`: current game day.
- `Store`: location, stage, current cash, opening cash, and opening day.
- `Product`: SKU, name, category, unit cost, retail price, base popularity, and adapted demand multiplier.
- `Inventory`: quantity, opening quantity, reorder threshold, and reorder target for a product at a specific location.
- `CustomerVisit`: anonymous store/day visit, optional purchased SKU and linked sale operation, quantity, and spend; no customer identity or personal data is stored.
- `AutomationRule`: whether a location's restock rule is enabled.
- `Operation`: day, timestamp, operation type, location, item breakdown, cash delta, stock deltas, and explanation.
- `AdaptationSnapshot`: persistent calculated multipliers and the sales signals that produced them.

The browser caches the latest full state, inventory, ledger view, summary, and automation settings in `localStorage` under `kiosk2chain-cache`. If the API is unavailable, the UI shows that cached snapshot in read-only mode; actions still require the API. A successful API load refreshes the snapshot. Clearing browser storage removes only this fallback cache, not the SQLite game.

On phones, the navigation is hidden behind a hamburger button and opens as a dismissible slide-out drawer. On desktop, the sidebar can be collapsed to an icon rail and expanded again; that preference is saved locally. Forms stack into narrow layouts, and wide inventory/ledger tables scroll inside their own containers instead of widening the page.

## Accounting rules and reconciliation

All monetary amounts are whole rubles (integer values). A store's cash is business money only. No operation silently adds cash or stock.

- **Delivery (`DELIVERY`)**: cost is `unit_cost × requested quantity`. If fully affordable, the store cash decreases by that exact cost and its stock increases by the requested amount. If cash is insufficient, the entire delivery is blocked: stock and cash remain unchanged, an explanatory blocked operation is stored, and the response/UI shows the exact shortfall.
- **Customer sale (`SALE`)**: cash increases by `retail_price × fulfilled quantity`; stock decreases by the fulfilled quantity. The sale API caps fulfillment at available stock and records any unfulfilled units. It never allows negative inventory. A fully unfulfillable request is blocked and logged with zero cash/stock delta.
- **Automatic restock (`AUTO_RESTOCK`)**: uses the same unit costs and stock/cash effects as a delivery. A skipped trigger is also logged, with requested quantity and the exact cash shortfall. No stock or cash changes on a skip.
- **Owner withdrawal (`OWNER_WITHDRAWAL`)**: subtracts cash from the chosen store and adds to the separate owner-withdrawn total. It is not revenue, COGS, or an operating expense. The UI always presents it separately from store cash.
- **Other expense (`OTHER_EXPENSE`)**: currently used for the 15,000 ₽ location opening cost. No recurring operating expenses are modeled (`operating_expenses` is zero).
- **Internal transfer (`TRANSFER`)**: writes a debit operation at the source and credit operation at the destination for the same amount. Network cash is unchanged.
- **Progression (`PROGRESSION`)**: records a newly reached stage; no cash or stock changes.

Every operation records its id, game day, server timestamp, type, store id, item details, cash delta, stock delta, and a human-readable explanation. Failed delivery, sale, withdrawal, and automation triggers have explicit zero-delta ledger entries when they are blocked/skipped.

The period summary uses an inclusive game-day range when `from_day` and/or `to_day` are supplied:

- Revenue = positive cash deltas from completed sales.
- COGS = sold units × the unit cost recorded on each sale item.
- Supply spend = cash paid on successful deliveries and auto-restocks.
- Net result = revenue − COGS − other expenses. Owner withdrawals and internal transfers are intentionally excluded.
- Store cash is the current combined balance across active stores. Owner withdrawn total is lifetime; the period view also shows period withdrawals.

**Cash and net result are different measures.** A sale increases cash by its full retail price, while COGS reduces profit as the product is sold. COGS is not a second cash payment at the point of sale: the merchandise was paid for when delivered, or was provided in the initial opening stock. Thus a period with sales from opening inventory and no deliveries can show cash increasing by the full sales revenue while net result is lower by COGS. The inventory reconciliation separately tracks units; the cash reconciliation tracks actual cash transactions.

Reconciliation verifies both:

1. `sum(opening store cash) + sum(all operation cash deltas) = current cash`
2. For each store/SKU, `opening stock + sum(operation stock deltas) = current stock`

Transfers reconcile per location and net to zero across the chain. The summary returns the calculated and actual figures, per-SKU stock checks, the difference, and a `balanced` status.

## Automation and adaptation

### Automatic restock

After the Store stage, each active location has a switchable rule (disabled by default). Configure a low-stock threshold and a target quantity (`target_quantity` must be greater than `threshold`). After the simulated day's sales, each SKU at or below the threshold is considered for replenishment up to its target. The order is placed only if the location's cash can pay its full cost. Otherwise the system records a skipped `AUTO_RESTOCK` operation with the exact shortfall. Manual deliveries are separate user-initiated operations.

### Demand adaptation

Adaptation is recalculated only when the player presses **Пересчитать по истории продаж**. For each product, the API counts units from recorded sales, divides by elapsed game days to estimate sales velocity, and calculates:

```text
multiplier = clamp(0.75 + 0.75 × (product velocity / highest product velocity), 0.75, 1.5)
```

If there are no sales, every multiplier remains `1.0`. Each calculation persists both the resulting SKU multipliers and the input signal (units sold and units/day) in an adaptation snapshot. The current multiplier affects the relative product-selection weight in future customer simulations only. Completed operations, sales, stock, and historic summaries are never recalculated or edited.

**Сбросить параметры адаптации** restores all product multipliers to `1.0` and removes adaptation snapshots while preserving game progress and operations. **Сбросить игру** deletes the whole game history, stores, automation settings, and adaptation, then creates the initial kiosk again.

## API overview

All API routes are local, unauthenticated development routes:

| Method | Route | Purpose |
|---|---|---|
| `GET` | `/api/health`, `/api/state` | Health and full game state |
| `GET` | `/api/inventory` | Inventory; supports `store_id`, `search`, and `low_stock` filters |
| `POST` | `/api/delivery` | Place a manual supply order |
| `POST` | `/api/sale` | Record a sale with stock-limited fulfillment |
| `POST` | `/api/withdrawal` | Withdraw owner money separately |
| `POST` | `/api/transfer` | Transfer cash between stores |
| `POST` | `/api/stores` | Open an additional location after progression unlock |
| `POST` | `/api/simulation` | Simulate exactly 5, 10, or 30 days |
| `GET`, `PUT` | `/api/automation` | Read/update each store's auto-restock settings |
| `GET` | `/api/operations` | Search/filter ledger by store, type, day range, and text |
| `GET` | `/api/summary` | Period totals and cash/stock reconciliation |
| `POST` | `/api/adaptation` | Recalculate demand parameters from historical sales |
| `POST` | `/api/adaptation/reset` | Reset multipliers without clearing history |
| `POST` | `/api/reset` | Reset the complete game |

### Local security scope

The API is unauthenticated and is intended only for local use. The backend and Vite development server bind to loopback addresses. Browser state-changing requests reject untrusted `Origin` headers and requests marked `Sec-Fetch-Site: cross-site`; CORS is limited to the local UI/API origins and the methods and headers the app needs. These protections mitigate cross-site browser requests, but they do not replace authentication or authorization if the app is adapted for network access. Do not expose the development API to an untrusted network.

## Verification

Run backend tests from the repository root:

```bash
python3 -m pip install -r services/api/requirements.txt
python3 -m pytest -q
```

Check the production frontend build:

```bash
npm --prefix services/web install
npm --prefix services/web run build
```

Manual smoke-check: run `python3 start.py`, open the UI, make a sale and delivery, confirm the operation rows and cash/stock reconciliation, simulate 5 days, toggle auto-restock, recalculate and reset adaptation, reload the page, then try the full-game reset.

## Repository layout

```text
services/
  api/          FastAPI routes, SQLAlchemy models, SQLite database
  web/          React + Vite + TypeScript responsive game UI
tests/          Focused API/accounting tests
start.py        One-command local setup and startup
README.md       Setup, rules, model, and verification guide
AI_WORK_LOG.md  Reviewable AI implementation and verification log
```

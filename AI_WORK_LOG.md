# Kiosk2Chain AI Work Log

This log is a reviewable project artifact. It contains no credentials, API keys, personal data, or private environment values.

## Request summary

Build a complete, local, Russian-language full-stack game that grows from a street kiosk into a retail chain. The requested scope included stock and SKU management, sales and supplier deliveries, strict separation of store cash from owner withdrawals, a detailed operation ledger and reconciliation, batch customer simulation, configurable auto-restock, sales-history-based adaptation, progression and reset controls, responsive game-oriented visuals, and setup/documentation requiring no paid APIs.

## Conversation history note

This log summarizes the project work and verification rather than reproducing a verbatim conversation transcript. Earlier conversation portions were summarized; no credentials, personal data, or local machine paths are included.

## Architectural choices

- **API and domain authority:** FastAPI implements business actions and simulation rules. The browser does not calculate or mutate accounting balances.
- **Persistence:** SQLAlchemy models persist game state, stores, catalog products, per-store inventory, automation settings, operations, and adaptation snapshots in a local SQLite database.
- **Customer data:** Simulated visits are anonymous records of location/day and optional purchase data; no personal identifiers are collected.
- **Accounting representation:** Whole-ruble integer amounts avoid floating-point rounding in cash deltas. Item-level sale records retain unit cost so COGS can be reconstructed independently from supply spend.
- **Append-only action history:** Sales, deliveries, owner withdrawals, restock decisions, store opening costs, transfers, and progression are recorded as operations with day, timestamp, item details, cash/stock deltas, and explanations. Blocked deliveries and restock skips are explicit zero-delta entries.
- **Inventory integrity:** Delivery adds stock after full affordability validation; sales fulfill only available units. Adaptation changes future product-selection weights, never historic entries.
- **Frontend:** React, Vite, and TypeScript provide a responsive Russian interface with dashboard, progression path, inventory actions and filters, searchable/filterable operations, period reconciliation, automation settings, adaptation signals, transfers, and reset confirmation.
- **Local fallback:** The frontend saves the most recent API snapshot in browser local storage. It can show cached state while the API is disconnected, but business mutations require the backend.
- **One-command local run:** `start.py` creates a project-local Python environment, installs backend/frontend dependencies, and starts the API and Vite development server.

## Accounting and simulation verification checklist

- [x] Delivery cost is unit cost × quantity; successful delivery reduces that store's cash and increases its stock.
- [x] Unaffordable delivery is rejected atomically, shows its exact shortfall, and is written to the ledger without changing cash or stock.
- [x] Sale cash equals retail price × fulfilled units; stock cannot be oversold, and partial/blocked fulfillment is explained.
- [x] Owner withdrawals reduce store cash and are counted separately from revenue, COGS, and other expenses.
- [x] Every recorded operation has a day, type, store, item breakdown, cash/stock deltas, timestamp, and explanation.
- [x] Period summary distinguishes sales revenue, COGS, supply spend, other expenses, net result, current cash, and withdrawn funds; the UI explains why cash flow and net result differ when opening inventory is sold.
- [x] Reconciliation checks opening cash plus operation cash deltas against current cash, and opening stock plus stock deltas against each current store/SKU quantity.
- [x] Batch simulation accepts 5, 10, or 30 days and records each actual sale and each auto-restock success/skip.
- [x] Automation logs insufficient-cash skips with the exact deficit; adaptation records sales signals and only affects future demand.
- [x] Adaptation reset preserves game history; full reset returns to a fresh initial game.
- [x] Inventory and operation lists expose the requested filters; state survives reloads in SQLite and a browser cache snapshot.

## Verification commands and results

Run the following checks after implementation or before submitting a change:

```bash
python3 -m pytest -q
npm --prefix services/web run build
```

| Check | Result | Notes |
|---|---|---|
| Backend focused tests | Passed: 15 tests | Covers initial state, delivery accounting, cash shortfall, partial sale, withdrawals, batch simulation, cash/COGS explanation, automation unlock/skip, multiple locations/transfers, adaptation, reset, invalid inputs, and cross-origin reset protection. |
| Frontend TypeScript/production build | Passed | `npm run build` runs `tsc -b` and Vite. |
| Local API/web smoke test | Passed | `python3 start.py` started both services; API health returned `ok`, Vite returned HTTP 200, and the browser UI completed a 5-day simulation and rendered the operation journal/reconciliation. |
| Responsive navigation check | Passed | At a phone-width viewport, the hamburger opens a slide-out menu and selecting a destination closes it; desktop sidebar collapses to a 76 px icon rail and expands back. |
| Phone-width responsive check | Passed | At a phone-width 312 CSS px viewport, all four main views (dashboard, inventory, ledger, management) stayed within the viewport with no horizontal page overflow. |
| Repository security/hygiene check | Passed | Source/docs scan found no credentials, personal contact data, or local home paths. Environment files, SQLite databases, virtual environments, dependency folders, and build output are ignored. Mutating API requests reject cross-origin browser requests; tests use temporary SQLite databases. |

## Known limitations

- This is a deterministic-rule game simulation, not a financial, tax, inventory valuation, or demand-forecasting product.
- Currency uses integer rubles; there are no taxes, salaries, rent, spoilage, supplier delays, or recurring operating expenses.
- Adaptation uses simple observed sales velocity, not statistical inference; low stock and product availability naturally constrain its historical sales signal.
- Browser fallback is a cached read-only snapshot. It does not queue mutations for later synchronization.
- The game is local and unauthenticated by design. Do not expose the development API to an untrusted network.

## Follow-up verification log

Append a dated entry for each review/submission:

```text
Date:
Change:
Commands/checks:
Result:
Reviewer notes:
```

### 2026-12-07 security and repository-hygiene audit

- Added ignore rules for environment files, SQLite databases and sidecars, Python virtual environments, dependencies, build output, and common OS metadata.
- Restricted the Vite dev server to loopback; narrowed CORS; blocked cross-origin state-changing API requests.
- Bounded API identifiers, money amounts, item batch size, and search inputs. Added validation coverage for invalid IDs/quantities and oversized batches.
- Isolated backend tests in temporary databases so tests cannot drop or modify the local game database.
- Scanned source, docs, scripts, tests, and configs for secrets and personal data. No secrets, contact details, or local machine paths were found. Numeric SVG coordinates and public npm package-lock integrity hashes matched broad phone/high-entropy heuristics and were reviewed as false positives.
- Backend tests: 15 passed. Frontend production build: passed. Oxlint reports one existing `react(set-state-in-effect)` warning in `services/web/src/App.tsx`; it is unrelated to this audit.

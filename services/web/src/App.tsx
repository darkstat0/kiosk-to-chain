import { useEffect, useMemo, useState } from 'react'
import type { FormEvent } from 'react'
import './App.css'

type Store = { id: number; name: string; district: string; cash: number; stage: string }
type ProductRow = {
  store_id: number; store_name: string; product_id: number; sku: string; name: string
  category: string; unit_cost: number; retail_price: number; quantity: number
  reorder_threshold: number; reorder_target: number; low_stock: boolean; demand_multiplier: number
}
type Operation = {
  id: number; day: number; type: string; store_id: number; store_name: string
  items: Array<{ name: string; sku: string; quantity: number; requested_quantity?: number; unit_cost: number; unit_price: number }>
  cash_delta: number; stock_delta: Record<string, number>; explanation: string; created_at: string | null
}
type Summary = {
  revenue: number; cogs: number; supply_spend: number; operating_expenses: number
  other_expenses: number; net_result: number; store_cash: number
  owner_withdrawn_period: number; owner_withdrawn_total: number
  reconciliation: { opening_cash: number; operation_cash_deltas: number; calculated_cash: number; actual_cash: number; difference: number; balanced: boolean; check: string }
}
type Progression = {
  stage: string; stage_name: string; revenue: number; completed_operations: number; active_stores: number
  next_stage: null | { name: string; revenue_required: number; operations_required?: number; stores_required?: number; revenue_progress: number; operations_progress?: number; stores_progress?: number; description: string }
  capabilities: { sku_limit: number; bulk_restock: boolean; multiple_locations: boolean; automation: boolean }
}
type GameState = {
  day: number; customer_count: number; stage: string; stage_name: string; progression: Progression; revenue: number
  store_cash: number; owner_withdrawn_total: number; stores: Store[]
  adaptation: { multipliers: Array<{ product_id: number; sku: string; name: string; value: number }>; latest: null | { day: number; parameters: unknown[]; sales_signals: Array<{ sku: string; name: string; units_sold: number; units_per_day: number }>; explanation: string } }
}
type Rule = { store_id: number; store_name: string; enabled: boolean; threshold: number; target_quantity: number; description: string }
type DeliveryCartItem = { product_id: number; name: string; sku: string; quantity: number; unit_cost: number }

const API = '/api'
const money = (value: number) => new Intl.NumberFormat('ru-RU', { style: 'currency', currency: 'RUB', maximumFractionDigits: 0 }).format(value)
const TYPES: Record<string, string> = {
  SALE: 'Продажа', DELIVERY: 'Поставка', AUTO_RESTOCK: 'Автопополнение',
  OWNER_WITHDRAWAL: 'Вывод владельца', OTHER_EXPENSE: 'Другой расход',
  TRANSFER: 'Перевод между точками', PROGRESSION: 'Новый этап',
}
const STAGES = [
  { id: 'kiosk', name: 'Ларёк', icon: '🏪' },
  { id: 'store', name: 'Магазин', icon: '🛍️' },
  { id: 'chain', name: 'Торговая сеть', icon: '🏬' },
]

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(`${API}${path}`, {
    ...init,
    headers: init?.body ? { 'Content-Type': 'application/json' } : undefined,
  })
  const body = await response.json().catch(() => null)
  if (!response.ok) {
    const detail = body?.detail
    throw new Error(typeof detail === 'string' ? detail : detail?.message ?? `Ошибка сервера (${response.status})`)
  }
  return body as T
}

function App() {
  const [page, setPage] = useState('Обзор')
  const [sidebarCollapsed, setSidebarCollapsed] = useState(
    () => window.localStorage.getItem('kiosk2chain-sidebar-collapsed') === 'true',
  )
  const [mobileMenuOpen, setMobileMenuOpen] = useState(false)
  const [state, setState] = useState<GameState | null>(null)
  const [inventory, setInventory] = useState<ProductRow[]>([])
  const [operations, setOperations] = useState<Operation[]>([])
  const [summary, setSummary] = useState<Summary | null>(null)
  const [rules, setRules] = useState<Rule[]>([])
  const [connectionState, setConnectionState] = useState<'server' | 'cache'>('server')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [storeId, setStoreId] = useState<number | ''>('')
  const [inventorySearch, setInventorySearch] = useState('')
  const [lowOnly, setLowOnly] = useState(false)
  const [operationSearch, setOperationSearch] = useState('')
  const [operationType, setOperationType] = useState('')
  const [operationStore, setOperationStore] = useState('')
  const [fromDay, setFromDay] = useState('')
  const [toDay, setToDay] = useState('')
  const [actionProduct, setActionProduct] = useState('')
  const [actionQuantity, setActionQuantity] = useState('1')
  const [deliveryCart, setDeliveryCart] = useState<DeliveryCartItem[]>([])
  const [withdrawAmount, setWithdrawAmount] = useState('')
  const [transferTo, setTransferTo] = useState('')
  const [transferAmount, setTransferAmount] = useState('')
  const [newStoreName, setNewStoreName] = useState('')
  const [newStoreDistrict, setNewStoreDistrict] = useState('')
  const [resetOpen, setResetOpen] = useState(false)

  const activeStoreId = storeId || state?.stores[0]?.id || 0
  const visibleInventory = useMemo(
    () => inventory.filter((item) => item.store_id === activeStoreId),
    [inventory, activeStoreId],
  )

  async function loadAll() {
    try {
      const [nextState, nextInventory, nextOperations, nextSummary, nextRules] = await Promise.all([
        request<GameState>('/state'),
        request<ProductRow[]>('/inventory'),
        request<Operation[]>('/operations?limit=5000'),
        request<Summary>('/summary'),
        request<Rule[]>('/automation'),
      ])
      const snapshot = { state: nextState, inventory: nextInventory, operations: nextOperations, summary: nextSummary, rules: nextRules }
      setState(nextState)
      setInventory(nextInventory)
      setOperations(nextOperations)
      setSummary(nextSummary)
      setRules(nextRules)
      setStoreId((current) => current || nextState.stores[0]?.id || '')
      setConnectionState('server')
      window.localStorage.setItem('kiosk2chain-cache', JSON.stringify(snapshot))
    } catch (caught) {
      const cached = window.localStorage.getItem('kiosk2chain-cache')
      if (!cached) throw caught
      const snapshot = JSON.parse(cached) as {
        state: GameState; inventory: ProductRow[]; operations: Operation[]; summary: Summary; rules: Rule[]
      }
      setState(snapshot.state)
      setInventory(snapshot.inventory)
      setOperations(snapshot.operations)
      setSummary(snapshot.summary)
      setRules(snapshot.rules)
      setStoreId((current) => current || snapshot.state.stores[0]?.id || '')
      setConnectionState('cache')
      setError('Сервер недоступен: показан последний локальный снимок. Игровые действия требуют подключения к API.')
    }
  }

  useEffect(() => {
    loadAll().catch((caught: unknown) => setError(caught instanceof Error ? caught.message : 'Не удалось загрузить игру'))
  }, [])

  useEffect(() => {
    window.localStorage.setItem('kiosk2chain-sidebar-collapsed', String(sidebarCollapsed))
  }, [sidebarCollapsed])

  useEffect(() => {
    if (!mobileMenuOpen) return
    function closeOnEscape(event: KeyboardEvent) {
      if (event.key === 'Escape') setMobileMenuOpen(false)
    }
    window.addEventListener('keydown', closeOnEscape)
    return () => window.removeEventListener('keydown', closeOnEscape)
  }, [mobileMenuOpen])

  async function perform(action: () => Promise<unknown>, success?: string): Promise<boolean> {
    setBusy(true)
    setError('')
    setNotice('')
    try {
      await action()
      if (success) setNotice(success)
      await loadAll()
      return true
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : 'Операция не выполнена')
      await loadAll().catch(() => undefined)
      return false
    } finally {
      setBusy(false)
    }
  }

  async function simulate(days: number) {
    await perform(
      () => request('/simulation', { method: 'POST', body: JSON.stringify({ days }) }),
      `Симуляция ${days} игровых дней завершена. Все продажи и срабатывания записаны в журнал.`,
    )
  }

  async function submitInventoryAction(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!activeStoreId || !actionProduct) return
    const quantity = Number(actionQuantity)
    if (!Number.isInteger(quantity) || quantity <= 0) {
      setError('Количество должно быть целым числом больше нуля.')
      return
    }

    await perform(
      () => request('/sale', {
        method: 'POST',
        body: JSON.stringify({ store_id: activeStoreId, items: [{ product_id: Number(actionProduct), quantity }] }),
      }),
      'Продажа записана.',
    )
    setActionQuantity('1')
  }

  function addDeliveryItem(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const product = visibleInventory.find((item) => item.product_id === Number(actionProduct))
    const quantity = Number(actionQuantity)
    if (!product || !Number.isInteger(quantity) || quantity <= 0) {
      setError('Выберите товар и укажите целое количество больше нуля.')
      return
    }
    if (!state?.progression.capabilities.bulk_restock && deliveryCart.some((item) => item.product_id !== product.product_id)) {
      setError('Пакетная поставка нескольких SKU откроется на этапе «Магазин».')
      return
    }
    setDeliveryCart((items) => {
      const existing = items.find((item) => item.product_id === product.product_id)
      if (existing) return items.map((item) => item.product_id === product.product_id ? { ...item, quantity: item.quantity + quantity } : item)
      return [...items, { product_id: product.product_id, name: product.name, sku: product.sku, quantity, unit_cost: product.unit_cost }]
    })
    setActionQuantity('1')
    setError('')
  }

  async function submitDeliveryCart() {
    if (!activeStoreId || deliveryCart.length === 0) return
    const ok = await perform(() => request('/delivery', {
      method: 'POST',
      body: JSON.stringify({
        store_id: activeStoreId,
        items: deliveryCart.map(({ product_id, quantity }) => ({ product_id, quantity })),
      }),
    }), 'Поставка принята; касса и остатки обновлены.')
    if (ok) setDeliveryCart([])
  }

  async function filterOperations(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const params = new URLSearchParams()
    if (operationStore) params.set('store_id', operationStore)
    if (operationType) params.set('operation_type', operationType)
    if (fromDay) params.set('from_day', fromDay)
    if (toDay) params.set('to_day', toDay)
    if (operationSearch) params.set('search', operationSearch)
    params.set('limit', '5000')
    setBusy(true)
    setError('')
    try {
      const [filtered, totals] = await Promise.all([
        request<Operation[]>(`/operations?${params}`),
        request<Summary>(`/summary?${new URLSearchParams({ ...(fromDay ? { from_day: fromDay } : {}), ...(toDay ? { to_day: toDay } : {}) })}`),
      ])
      setOperations(filtered)
      setSummary(totals)
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : 'Не удалось отфильтровать журнал')
    } finally {
      setBusy(false)
    }
  }

  async function filterInventory(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const params = new URLSearchParams()
    if (storeId) params.set('store_id', String(storeId))
    if (inventorySearch) params.set('search', inventorySearch)
    if (lowOnly) params.set('low_stock', 'true')
    setBusy(true)
    setError('')
    try {
      setInventory(await request<ProductRow[]>(`/inventory?${params}`))
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : 'Не удалось отфильтровать склад')
    } finally {
      setBusy(false)
    }
  }

  async function saveRule(rule: Rule, form: FormEvent<HTMLFormElement>) {
    form.preventDefault()
    const data = new FormData(form.currentTarget)
    await perform(() => request('/automation', {
      method: 'PUT',
      body: JSON.stringify({
        store_id: rule.store_id,
        enabled: data.get('enabled') === 'on',
        threshold: Number(data.get('threshold')),
        target_quantity: Number(data.get('target_quantity')),
      }),
    }), `Правило для точки «${rule.store_name}» сохранено.`)
  }

  return (
    <div className={`app-shell ${sidebarCollapsed ? 'sidebar-collapsed' : ''} ${mobileMenuOpen ? 'mobile-menu-open' : ''}`}>
      <header className="mobile-header">
        <a className="brand" href="#" onClick={(event) => { event.preventDefault(); setPage('Обзор'); setMobileMenuOpen(false) }}>
          <span className="brand-icon">К</span>
          <span className="brand-copy"><strong>Kiosk2Chain</strong><small>из ларька — в сеть</small></span>
        </a>
        <button
          className="menu-toggle mobile-toggle"
          type="button"
          aria-label={mobileMenuOpen ? 'Закрыть меню' : 'Открыть меню'}
          aria-expanded={mobileMenuOpen}
          aria-controls="primary-navigation"
          onClick={() => setMobileMenuOpen((open) => !open)}
        >
          <span className="hamburger-icon" aria-hidden="true"><i /><i /><i /></span>
        </button>
      </header>
      {mobileMenuOpen && <button className="menu-backdrop" aria-label="Закрыть меню" onClick={() => setMobileMenuOpen(false)} />}
      <aside className={`sidebar ${mobileMenuOpen ? 'mobile-open' : ''}`}>
        <div className="sidebar-header">
          <a className="brand" href="#" onClick={(event) => { event.preventDefault(); setPage('Обзор'); setMobileMenuOpen(false) }}>
            <span className="brand-icon">К</span>
            <span className="brand-copy"><strong>Kiosk2Chain</strong><small>из ларька — в сеть</small></span>
          </a>
          <button
            className="menu-toggle desktop-toggle"
            type="button"
            aria-label={sidebarCollapsed ? 'Развернуть меню' : 'Свернуть меню'}
            aria-expanded={!sidebarCollapsed}
            aria-controls="primary-navigation"
            title={sidebarCollapsed ? 'Развернуть меню' : 'Свернуть меню'}
            onClick={() => setSidebarCollapsed((collapsed) => !collapsed)}
          >
            <span aria-hidden="true">{sidebarCollapsed ? '›' : '‹'}</span>
          </button>
          <button className="menu-toggle drawer-close" type="button" aria-label="Закрыть меню" onClick={() => setMobileMenuOpen(false)}>×</button>
        </div>
        <div className="side-label">ИГРА</div>
        <nav id="primary-navigation" aria-label="Основная навигация">
          {['Обзор', 'Склад и товары', 'Журнал операций', 'Управление'].map((item, index) => (
            <button key={item} aria-label={item} title={sidebarCollapsed ? item : undefined} className={`nav-item ${page === item ? 'selected' : ''}`} onClick={() => { setPage(item); setMobileMenuOpen(false) }}>
              <span aria-hidden="true">{['◫', '▦', '↕', '⚙'][index]}</span><span className="nav-label">{item}</span>
            </button>
          ))}
        </nav>
        <div className="sidebar-bottom">
          <div className="day-mark"><span className="pulse" /><span className="day-label">ИГРОВОЙ ДЕНЬ</span><strong>{state?.day ?? '—'}</strong></div>
          <small>{connectionState === 'server' ? 'SQLite синхронизирована' : 'Режим локального снимка'}</small>
        </div>
      </aside>

      <main className="main-content">
        <header className="topbar">
          <div><span className="eyebrow">ВАШ БИЗНЕС</span><h1>{page}</h1></div>
          <div className="topbar-right">
            {state && <span className="stage-tag">{state.stage_name}</span>}
            <button className="button primary" aria-label="Симулировать 5 дней" disabled={busy} onClick={() => simulate(5)}><span className="button-icon">▶</span><span className="button-label">Симулировать 5 дней</span></button>
          </div>
        </header>
        {error && <div role="alert" className="message error">{error}<button onClick={() => setError('')}>×</button></div>}
        {notice && <div role="status" className="message success">{notice}<button onClick={() => setNotice('')}>×</button></div>}
        {busy && <div className="busy-indicator">Сохраняем изменения…</div>}

        {page === 'Обзор' && state && summary && (
          <>
            <section className="hero-panel">
              <div className="hero-copy">
                <span className="eyebrow">ДЕНЬ {state.day} · {state.stores.length} {state.stores.length === 1 ? 'ТОЧКА' : 'ТОЧКИ'}</span>
                <h2>Постройте сеть,<br />которая работает.</h2>
                <p>Управляйте ассортиментом, следите за кассой и растите от уличного ларька до розничной сети.</p>
                <div className="hero-buttons">
                  <button className="button light" onClick={() => setPage('Склад и товары')}>Управлять складом <span>→</span></button>
                  <button className="button translucent" onClick={() => simulate(10)}>Прожить 10 дней</button>
                </div>
              </div>
              <div className="store-illustration" aria-label="Симуляция работающего магазина">
                <div className="sun" /><div className="cloud cloud-a" /><div className="cloud cloud-b" />
                <div className="street-sign">ОТКРЫТО</div><div className="awning"><i /><i /><i /><i /><i /><i /></div>
                <div className="shop-window"><span>ВОДА · СНЭКИ · КОФЕ</span><b>24/7</b></div>
                <div className="shop-door" /><div className="shop-base" />
                <div className="customer customer-one">🧍</div><div className="customer customer-two">🧍‍♀️</div>
                <div className="activity-pill">● Работа кипит</div>
              </div>
            </section>

            <section className="kpi-grid">
              <article className="kpi-card"><div className="kpi-top"><span>Касса магазина</span><span className="kpi-icon blue">₽</span></div><strong>{money(state.store_cash)}</strong><small>Деньги бизнеса · доступны для закупок</small></article>
              <article className="kpi-card"><div className="kpi-top"><span>Выручка</span><span className="kpi-icon green">↗</span></div><strong>{money(state.revenue)}</strong><small>Фактические продажи за всё время</small></article>
              <article className="kpi-card"><div className="kpi-top"><span>Забрано себе</span><span className="kpi-icon amber">⇢</span></div><strong>{money(state.owner_withdrawn_total)}</strong><small>Вывод владельца · не выручка</small></article>
              <article className="kpi-card"><div className="kpi-top"><span>Результат периода</span><span className="kpi-icon violet">∑</span></div><strong className={summary.net_result >= 0 ? 'positive' : 'negative'}>{money(summary.net_result)}</strong><small>Выручка − себестоимость − расходы</small></article>
              <article className="kpi-card"><div className="kpi-top"><span>Покупатели</span><span className="kpi-icon blue">♙</span></div><strong>{state.customer_count.toLocaleString('ru-RU')}</strong><small>Анонимные визиты за всё время</small></article>
            </section>

            <section className="stage-panel">
              <div className="section-heading"><div><span className="eyebrow">ВАШ ПУТЬ</span><h2>От одной точки к сети</h2></div><span className="muted">{state.progression.completed_operations} операций</span></div>
              <div className="stage-track">
                {STAGES.map((stage, index) => {
                  const activeIndex = STAGES.findIndex((entry) => entry.id === state.stage)
                  const complete = index < activeIndex
                  const active = index === activeIndex
                  return <div key={stage.id} className={`stage-step ${active ? 'active' : ''} ${complete ? 'complete' : ''}`}>
                    <span className="stage-icon">{stage.icon}</span><div><strong>{stage.name}</strong><small>{index === 0 ? 'Старт бизнеса' : index === 1 ? 'До 8 SKU · вторая точка' : 'До 12 SKU · сеть локаций'}</small></div>
                    <span className="stage-status">{complete ? '✓' : active ? 'СЕЙЧАС' : 'ЗАКРЫТО'}</span>
                  </div>
                })}
              </div>
              {state.progression.next_stage && <div className="next-requirement">
                <span>🎯</span><div><strong>Следующая цель: {state.progression.next_stage.name}</strong><small>{state.progression.next_stage.description}</small></div>
                <div className="progress-mini"><i style={{ width: `${Math.min(100, state.progression.next_stage.revenue_progress / state.progression.next_stage.revenue_required * 100)}%` }} /></div>
                <b>{Math.round(state.progression.next_stage.revenue_progress / state.progression.next_stage.revenue_required * 100)}%</b>
              </div>}
            </section>

            <div className="dashboard-lower">
              <section className="panel store-panel">
                <div className="section-heading"><div><span className="eyebrow">ТОЧКИ ПРОДАЖ</span><h2>Ваши магазины</h2></div><button className="text-button" onClick={() => setPage('Управление')}>Управление →</button></div>
                <div className="store-cards">
                  {state.stores.map((store, index) => <article className="store-card" key={store.id}>
                    <div className={`store-emoji store-color-${index % 3}`}>{index === 0 ? '🏪' : '🏬'}</div>
                    <div className="store-details"><strong>{store.name}</strong><small>{store.district} · {store.stage === 'kiosk' ? 'Ларёк' : store.stage === 'store' ? 'Магазин' : 'Сеть'}</small></div>
                    <div className="store-balance"><small>КАССА</small><strong>{money(store.cash)}</strong></div>
                    <span className="open-status"><i />Работает</span>
                  </article>)}
                </div>
              </section>
              <section className="panel simulation-panel">
                <div className="section-heading"><div><span className="eyebrow">ВРЕМЯ ВПЕРЁД</span><h2>Поток операций</h2></div><span className="activity-icon">◷</span></div>
                <p>Смоделируйте покупательский спрос, продажи, поставки и работу авто-пополнения.</p>
                <div className="simulation-buttons">
                  {[5, 10, 30].map((days) => <button key={days} className="simulation-choice" disabled={busy} onClick={() => simulate(days)}><strong>{days}</strong><small>дней</small></button>)}
                </div>
                <div className="simulation-note">Каждая продажа и каждая попытка автозаказа попадает в журнал.</div>
              </section>
            </div>
          </>
        )}

        {page === 'Склад и товары' && (
          <section className="panel page-panel">
            <div className="section-heading"><div><span className="eyebrow">ТОВАРООБОРОТ</span><h2>Склад и операции с товаром</h2></div><span className="tag">{visibleInventory.length} SKU в точке</span></div>
            <form className="filter-bar" onSubmit={filterInventory}>
              <label>Точка<select value={storeId} onChange={(event) => setStoreId(Number(event.target.value))}>{state?.stores.map((store) => <option key={store.id} value={store.id}>{store.name}</option>)}</select></label>
              <label className="search-field">Поиск<input value={inventorySearch} onChange={(event) => setInventorySearch(event.target.value)} placeholder="Название, SKU или категория" /></label>
              <label className="check-filter"><input type="checkbox" checked={lowOnly} onChange={(event) => setLowOnly(event.target.checked)} />Только низкий остаток</label>
              <button className="button secondary">Найти</button>
            </form>
            <div className="inventory-actions">
              <form className="compact-action" onSubmit={submitInventoryAction}>
                <div><strong>Продать товар</strong><small>При нехватке остатка продастся только доступное количество.</small></div>
                <select required value={actionProduct} onChange={(event) => setActionProduct(event.target.value)}><option value="">Выберите SKU</option>{visibleInventory.map((item) => <option key={item.product_id} value={item.product_id}>{item.name} · {item.quantity} шт.</option>)}</select>
                <input aria-label="Количество для продажи" type="number" min="1" value={actionQuantity} onChange={(event) => setActionQuantity(event.target.value)} />
                <button className="button primary" disabled={busy}>Продать</button>
              </form>
              <form className="compact-action" onSubmit={addDeliveryItem}>
                <div><strong>Заказать поставку</strong><small>Стоимость = закупочная цена × количество; при нехватке кассы заказ блокируется.</small></div>
                <select required value={actionProduct} onChange={(event) => setActionProduct(event.target.value)}><option value="">Выберите SKU</option>{visibleInventory.map((item) => <option key={item.product_id} value={item.product_id}>{item.name} · {money(item.unit_cost)}/шт.</option>)}</select>
                <input aria-label="Количество для поставки" type="number" min="1" value={actionQuantity} onChange={(event) => setActionQuantity(event.target.value)} />
                <button className="button secondary" disabled={busy}>Добавить SKU</button>
              </form>
            </div>
            {deliveryCart.length > 0 && <div className="delivery-cart">
              <div><strong>Корзина поставки · {deliveryCart.length} SKU</strong><small>{deliveryCart.map((item) => `${item.name}: ${item.quantity} шт.`).join(' · ')}</small></div>
              <strong>Итого: {money(deliveryCart.reduce((total, item) => total + item.quantity * item.unit_cost, 0))}</strong>
              <button className="button primary" disabled={busy} onClick={() => void submitDeliveryCart()}>Оплатить и принять</button>
              <button className="remove-cart" onClick={() => setDeliveryCart([])}>Очистить</button>
            </div>}
            <div className="table-scroll"><table><thead><tr><th>Товар / SKU</th><th>Категория</th><th>Закупка</th><th>Розница</th><th>Остаток</th><th>Автозаказ</th></tr></thead>
              <tbody>{visibleInventory.map((item) => <tr key={`${item.store_id}-${item.product_id}`}>
                <td><strong>{item.name}</strong><small>{item.sku}</small></td><td>{item.category}</td><td>{money(item.unit_cost)}</td><td>{money(item.retail_price)}</td>
                <td><span className={`stock-count ${item.low_stock ? 'low' : ''}`}>{item.quantity} шт.{item.low_stock && <small>МАЛО</small>}</span></td>
                <td>≤ {item.reorder_threshold} → {item.reorder_target} шт.</td>
              </tr>)}</tbody></table>
            </div>
            {visibleInventory.length === 0 && <div className="empty-state">По вашему запросу товаров не найдено.</div>}
          </section>
        )}

        {page === 'Журнал операций' && summary && (
          <>
            <section className="summary-grid">
              <div className="summary-card"><small>ВЫРУЧКА</small><strong>{money(summary.revenue)}</strong></div>
              <div className="summary-card"><small>СЕБЕСТОИМОСТЬ ПРОДАЖ</small><strong>{money(summary.cogs)}</strong></div>
              <div className="summary-card"><small>ЗАКУПКИ</small><strong>{money(summary.supply_spend)}</strong></div>
              <div className="summary-card"><small>ОПЕРАЦИОННЫЕ РАСХОДЫ</small><strong>{money(summary.operating_expenses)}</strong></div>
              <div className="summary-card"><small>ДРУГИЕ РАСХОДЫ</small><strong>{money(summary.other_expenses)}</strong></div>
              <div className="summary-card"><small>ЧИСТЫЙ РЕЗУЛЬТАТ</small><strong className={summary.net_result >= 0 ? 'positive' : 'negative'}>{money(summary.net_result)}</strong></div>
            </section>
            <div className="accounting-note">
              <strong>Касса — это движение денег, результат — прибыль.</strong>
              <span>Касса меняется только от фактических платежей. Себестоимость проданного товара уменьшает чистый результат при продаже, но не списывается повторно из кассы: товарный остаток уже был оплачен поставщику или выдан как начальный запас. Поэтому касса может увеличиться на всю выручку, а прибыль быть меньше на COGS.</span>
            </div>
            <section className="panel page-panel">
              <div className="section-heading"><div><span className="eyebrow">ПРОЗРАЧНЫЙ УЧЁТ</span><h2>Журнал операций</h2></div></div>
              <form className="filter-bar history-filters" onSubmit={filterOperations}>
                <label>Точка<select value={operationStore} onChange={(event) => setOperationStore(event.target.value)}><option value="">Все точки</option>{state?.stores.map((store) => <option key={store.id} value={store.id}>{store.name}</option>)}</select></label>
                <label>Тип<select value={operationType} onChange={(event) => setOperationType(event.target.value)}><option value="">Все операции</option>{Object.entries(TYPES).map(([type, title]) => <option key={type} value={type}>{title}</option>)}</select></label>
                <label>С дня<input type="number" min="1" value={fromDay} onChange={(event) => setFromDay(event.target.value)} placeholder="1" /></label>
                <label>По день<input type="number" min="1" value={toDay} onChange={(event) => setToDay(event.target.value)} placeholder={String(state?.day ?? '')} /></label>
                <label className="search-field">Поиск<input value={operationSearch} onChange={(event) => setOperationSearch(event.target.value)} placeholder="Товар или объяснение" /></label>
                <button className="button secondary">Применить</button>
              </form>
              <div className="table-scroll"><table><thead><tr><th>День / ID</th><th>Операция</th><th>Точка</th><th>Товары и изменение остатка</th><th>Изменение кассы</th><th>Пояснение</th></tr></thead>
                <tbody>{operations.map((operation) => <tr key={operation.id}>
                  <td>День {operation.day}<small>#{operation.id}</small></td>
                  <td><span className={`type-badge type-${operation.type.toLowerCase()}`}>{TYPES[operation.type] ?? operation.type}</span></td>
                  <td>{operation.store_name}</td>
                  <td>{operation.items.length ? operation.items.map((item, index) => <small key={`${item.sku}-${index}`}>{item.name}: {item.quantity} шт.{item.requested_quantity && item.requested_quantity !== item.quantity ? ` из ${item.requested_quantity}` : ''}</small>) : '—'}</td>
                  <td className={operation.cash_delta > 0 ? 'positive' : operation.cash_delta < 0 ? 'negative' : ''}>{money(operation.cash_delta)}</td>
                  <td className="explanation-cell">{operation.explanation}</td>
                </tr>)}</tbody></table></div>
              {operations.length === 0 && <div className="empty-state">Операций по выбранным фильтрам нет.</div>}
            </section>
            <section className="panel reconciliation-panel">
              <div><span className="eyebrow">СВЕРКА КАССЫ</span><h2>{summary.reconciliation.balanced ? '✓ Баланс подтверждён' : '⚠ Найдено расхождение'}</h2><p>{summary.reconciliation.check}</p></div>
              <div className="reconciliation-values"><span>Начальная касса <b>{money(summary.reconciliation.opening_cash)}</b></span><span>Все дельты операций <b>{money(summary.reconciliation.operation_cash_deltas)}</b></span><span>Расчётная касса <b>{money(summary.reconciliation.calculated_cash)}</b></span><span>Фактическая касса <b>{money(summary.reconciliation.actual_cash)}</b></span><span>Разница <b>{money(summary.reconciliation.difference)}</b></span></div>
              <div className="withdrawal-note">Выведено владельцем за период: <strong>{money(summary.owner_withdrawn_period)}</strong> · за всё время: <strong>{money(summary.owner_withdrawn_total)}</strong>. Вывод не является выручкой или расходом бизнеса.</div>
            </section>
          </>
        )}

        {page === 'Управление' && state && (
          <>
            <section className="panel page-panel">
              <div className="section-heading"><div><span className="eyebrow">ЛОКАЦИИ И КАССЫ</span><h2>Точки продаж</h2></div><span className="tag">{state.stores.length} активных</span></div>
              <div className="store-cards">
                {state.stores.map((store) => <article className="store-card" key={store.id}>
                  <div className="store-emoji">🏪</div><div className="store-details"><strong>{store.name}</strong><small>{store.district} · {STAGES.find((stage) => stage.id === store.stage)?.name ?? store.stage}</small></div>
                  <div className="store-balance"><small>КАССА</small><strong>{money(store.cash)}</strong></div>
                </article>)}
              </div>
              {state.progression.capabilities.multiple_locations && <form className="management-form" onSubmit={(event) => {
                event.preventDefault()
                const source = state.stores.find((store) => store.id === activeStoreId) ?? state.stores[0]
                void perform(() => request('/stores', { method: 'POST', body: JSON.stringify({ source_store_id: source.id, name: newStoreName, district: newStoreDistrict }) }), 'Точка открыта; внесите деньги переводом и настройте поставки.')
                setNewStoreName(''); setNewStoreDistrict('')
              }}>
                <h3>Открыть новую точку</h3><p>Запуск стоит 15 000 ₽ из кассы выбранной точки; новая точка начнёт с нулевой кассы.</p>
                <label>Название<input required value={newStoreName} onChange={(event) => setNewStoreName(event.target.value)} placeholder="Например, Магазин у парка" /></label>
                <label>Район<input required value={newStoreDistrict} onChange={(event) => setNewStoreDistrict(event.target.value)} placeholder="Район города" /></label>
                <button className="button primary" disabled={busy}>Открыть за 15 000 ₽</button>
              </form>}
              {!state.progression.capabilities.multiple_locations && <div className="locked-note">Открытие новых точек станет доступно после достижения этапа «Магазин».</div>}
              {state.stores.length > 1 && <form className="management-form transfer-form" onSubmit={(event) => {
                event.preventDefault()
                void perform(() => request('/transfer', { method: 'POST', body: JSON.stringify({ source_store_id: activeStoreId, destination_store_id: Number(transferTo), amount: Number(transferAmount) }) }), 'Перевод между кассами отражён двумя операциями.')
              }}>
                <h3>Перевести деньги между точками</h3><p>Внутренний перевод не считается доходом или расходом сети.</p>
                <label>Из точки<select value={storeId} onChange={(event) => setStoreId(Number(event.target.value))}>{state.stores.map((store) => <option key={store.id} value={store.id}>{store.name}</option>)}</select></label>
                <label>В точку<select required value={transferTo} onChange={(event) => setTransferTo(event.target.value)}><option value="">Выберите точку</option>{state.stores.filter((store) => store.id !== activeStoreId).map((store) => <option key={store.id} value={store.id}>{store.name}</option>)}</select></label>
                <label>Сумма, ₽<input required min="1" type="number" value={transferAmount} onChange={(event) => setTransferAmount(event.target.value)} /></label>
                <button className="button secondary" disabled={busy}>Перевести</button>
              </form>}
            </section>

            <section className="panel page-panel automation-section">
              <div className="section-heading"><div><span className="eyebrow">ПРАВИЛО ЗАКУПОК</span><h2>Автоматическое пополнение</h2></div><span className="tag">Каждый запуск фиксируется</span></div>
              <p className="panel-intro">После продаж система проверяет остатки. Если товара не больше порога — заказывает до цели, только когда касса покрывает полную стоимость. При нехватке денег в журнал попадает пропуск и точная сумма дефицита.</p>
              {state.progression.capabilities.automation
                ? <div className="rule-list">{rules.map((rule) => <form key={rule.store_id} className="rule-card" onSubmit={(event) => void saveRule(rule, event)}>
                  <div className="rule-title"><div><strong>{rule.store_name}</strong><small>{rule.description}</small></div><label className="switch"><input name="enabled" type="checkbox" defaultChecked={rule.enabled} /><span /></label></div>
                  <div className="rule-settings"><label>Порог остатка<input name="threshold" type="number" min="0" defaultValue={rule.threshold} /></label><span>→</span><label>Целевой запас<input name="target_quantity" type="number" min="1" defaultValue={rule.target_quantity} /></label><button className="button secondary">Сохранить</button></div>
                </form>)}</div>
                : <div className="locked-note">Автоматическое пополнение и правила для точек откроются на этапе «Магазин» — выполните условия по выручке и операциям.</div>}
            </section>

            <section className="panel page-panel adaptation-section">
              <div className="section-heading"><div><span className="eyebrow">СПРОС НА ОСНОВЕ ДАННЫХ</span><h2>Адаптация спроса</h2></div><span className="tag">Только будущие симуляции</span></div>
              <p className="panel-intro">По команде пересчитываются коэффициенты популярности на основе проданных единиц и скорости продаж по каждому SKU. Исторические операции и остатки задним числом не меняются.</p>
              <div className="adaptation-actions">
                <button className="button primary" disabled={busy} onClick={() => perform(() => request('/adaptation', { method: 'POST', body: JSON.stringify({ action: 'recalculate' }) }), 'Параметры будущего спроса обновлены по истории продаж.')}>Пересчитать по истории продаж</button>
                <button className="button secondary" disabled={busy} onClick={() => perform(() => request('/adaptation/reset', { method: 'POST' }), 'Коэффициенты спроса сброшены; история операций сохранена.')}>Сбросить параметры адаптации</button>
              </div>
              <div className="multiplier-grid">{state.adaptation.multipliers.map((item) => <div className="multiplier-card" key={item.product_id}><small>{item.sku}</small><strong>{item.name}</strong><span>×{item.value.toFixed(2)}</span></div>)}</div>
              {state.adaptation.latest && <div className="signals">
                <h3>Последний расчёт · день {state.adaptation.latest.day}</h3><p>{state.adaptation.latest.explanation}</p>
                <div className="table-scroll"><table><thead><tr><th>Товар</th><th>Продано всего</th><th>Единиц в день</th><th>Новый коэффициент</th></tr></thead><tbody>
                  {state.adaptation.latest.sales_signals.map((signal) => <tr key={signal.sku}><td>{signal.name} <small>{signal.sku}</small></td><td>{signal.units_sold}</td><td>{signal.units_per_day}</td><td>×{state.adaptation.multipliers.find((item) => item.sku === signal.sku)?.value.toFixed(2) ?? '1.00'}</td></tr>)}
                </tbody></table></div>
              </div>}
            </section>

            <section className="panel page-panel owner-panel">
              <div><span className="eyebrow">ЛИЧНЫЕ СРЕДСТВА</span><h2>Вывод владельца</h2><p>Вывод уменьшает кассу точки, но не влияет на выручку, прибыль или товарный запас. Забрано всего: <strong>{money(state.owner_withdrawn_total)}</strong>.</p></div>
              <form onSubmit={(event) => { event.preventDefault(); void perform(() => request('/withdrawal', { method: 'POST', body: JSON.stringify({ store_id: activeStoreId, amount: Number(withdrawAmount) }) }), 'Вывод записан отдельно от выручки.'); setWithdrawAmount('') }}>
                <label>Точка<select value={storeId} onChange={(event) => setStoreId(Number(event.target.value))}>{state.stores.map((store) => <option key={store.id} value={store.id}>{store.name} · {money(store.cash)}</option>)}</select></label>
                <label>Сумма, ₽<input required min="1" type="number" value={withdrawAmount} onChange={(event) => setWithdrawAmount(event.target.value)} /></label>
                <button className="button secondary" disabled={busy}>Вывести деньги</button>
              </form>
            </section>

            <section className="reset-panel">
              <div><strong>Начать новую игру</strong><p>Удалить точки, кассу, историю операций и параметры адаптации.</p></div>
              <button className="button danger" onClick={() => setResetOpen(true)}>Сбросить игру</button>
            </section>
          </>
        )}
      </main>
      {resetOpen && <div className="dialog-backdrop" role="presentation"><section className="confirm-dialog" role="dialog" aria-modal="true" aria-labelledby="reset-title">
        <span className="warning-icon">!</span><h2 id="reset-title">Удалить весь прогресс?</h2><p>Все точки, операции, остатки и адаптация будут сброшены. Действие необратимо.</p>
        <div><button className="button secondary" onClick={() => setResetOpen(false)}>Отмена</button><button className="button danger" onClick={() => { setResetOpen(false); void perform(() => request('/reset', { method: 'POST' }), 'Новая игра создана.') }}>Удалить и начать заново</button></div>
      </section></div>}
    </div>
  )
}

export default App

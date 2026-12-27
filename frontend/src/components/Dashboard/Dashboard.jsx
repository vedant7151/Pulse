import { useEffect, useMemo, useRef, useState } from 'react'
import {
  IS_SAME_ORIGIN_API, WS_URL, downloadPDF, fetchAnomalies, fetchAssets, fetchAvailableForecasts,
  fetchCandles, fetchCorrelations, fetchForecast, fetchLiveMarket, fetchMovers,
  fetchScatter, fetchSectors, fetchSpreads, triggerForecast,
} from '../../api/client'
import { useAuth } from '../../context/AuthContext'
import LiveTickerStrip, { formatCryptoPrice } from './LiveTickerStrip'
import {
  CorrelationHeatmap, ExchangeSpreadChart, ForecastActualChart,
  PriceVolumeChart, SectorDominanceChart, VolatilityScatterChart,
} from './Charts'
import {
  Activity, AlertTriangle, BarChart2, Download, Flame, Globe,
  Grid, PieChart, RefreshCw, TrendingDown, TrendingUp,
} from 'lucide-react'

function Card({ title, icon: Icon, children, loading, error, badge, right }) {
  return (
    <div className="card flex flex-col gap-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <Icon className="w-4 h-4 text-blue-400" />
          <h3 className="font-medium text-slate-200 text-sm">{title}</h3>
          {badge && (
            <span className="text-[11px] bg-blue-900/40 text-blue-300 border border-blue-800 px-2 py-0.5 rounded-full">
              {badge}
            </span>
          )}
        </div>
        {right}
      </div>
      {loading ? (
        <div className="h-52 flex items-center justify-center">
          <div className="w-6 h-6 border-2 border-blue-500 border-t-transparent rounded-full animate-spin" />
        </div>
      ) : error ? (
        <div className="h-52 flex items-center justify-center">
          <p className="text-red-400 text-sm">{error}</p>
        </div>
      ) : (
        children
      )}
    </div>
  )
}

function MoversTable({ movers, tab, setTab, onSelect }) {
  const rows = movers?.[tab] || []
  return (
    <div className="flex flex-col gap-2">
      <div className="flex gap-1 text-xs">
        {[
          { id: 'gainers', label: 'Top Gainers', Icon: TrendingUp },
          { id: 'losers', label: 'Top Losers', Icon: TrendingDown },
          { id: 'by_volume', label: 'Volume', Icon: Flame },
        ].map(({ id, label, Icon }) => (
          <button
            key={id}
            onClick={() => setTab(id)}
            className={`flex items-center gap-1 px-2.5 py-1 rounded-md transition-colors ${
              tab === id ? 'bg-blue-600 text-white' : 'bg-slate-800 text-slate-400 hover:text-slate-200'
            }`}
          >
            <Icon className="w-3 h-3" /> {label}
          </button>
        ))}
      </div>
      <div className="overflow-x-auto">
        <table className="w-full text-xs">
          <thead>
            <tr className="text-slate-500 border-b border-slate-800">
              <th className="text-left py-1.5">Asset</th>
              <th className="text-left py-1.5">Sector</th>
              <th className="text-right py-1.5">Price</th>
              <th className="text-right py-1.5">24h %</th>
              <th className="text-right py-1.5">24h Vol</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((r) => (
              <tr
                key={r.symbol}
                onClick={() => onSelect(r.symbol)}
                className="border-b border-slate-800/50 hover:bg-slate-800/40 cursor-pointer"
              >
                <td className="py-1.5 font-medium text-white">{r.symbol.replace('-USD', '')}</td>
                <td className="py-1.5 text-slate-400">{r.category}</td>
                <td className="py-1.5 text-right text-slate-200 tabular-nums">{formatCryptoPrice(r.price)}</td>
                <td className={`py-1.5 text-right tabular-nums ${r.change_24h_pct >= 0 ? 'text-emerald-400' : 'text-red-400'}`}>
                  {r.change_24h_pct >= 0 ? '+' : ''}{r.change_24h_pct.toFixed(2)}%
                </td>
                <td className="py-1.5 text-right text-slate-400 tabular-nums">
                  ${(r.volume_24h / 1_000_000).toFixed(1)}M
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  )
}

export default function Dashboard() {
  const { role } = useAuth()

  const [assets, setAssets] = useState([])
  const [liveMap, setLiveMap] = useState({})
  const [flashMap, setFlashMap] = useState({})
  const [wsStatus, setWsStatus] = useState('connecting')
  const [health, setHealth] = useState([])

  const [selectedSector, setSelectedSector] = useState('All')
  const [selectedSymbol, setSelectedSymbol] = useState('BTC-USD')
  const [candleTf, setCandleTf] = useState('1h')
  const [exchange, setExchange] = useState('coinbase')
  const [forecastTf, setForecastTf] = useState('1d')
  const [moverTab, setMoverTab] = useState('gainers')
  const [anomFilter, setAnomFilter] = useState('all')

  const [candles, setCandles] = useState([])
  const [sectors, setSectors] = useState([])
  const [spreads, setSpreads] = useState([])
  const [movers, setMovers] = useState(null)
  const [scatter, setScatter] = useState([])
  const [corr, setCorr] = useState(null)
  const [anomalies, setAnomalies] = useState([])
  const [forecast, setForecast] = useState(null)
  const [availForecasts, setAvailForecasts] = useState([])

  const [loading, setLoading] = useState({})
  const [errors, setErrors] = useState({})
  const [pdfLoading, setPdfLoading] = useState(false)
  const [fcRunning, setFcRunning] = useState(false)

  const flashTimers = useRef({})

  const load = (key, fn, setter) => {
    setLoading((p) => ({ ...p, [key]: true }))
    setErrors((p) => ({ ...p, [key]: null }))
    fn()
      .then(setter)
      .catch(() => setErrors((p) => ({ ...p, [key]: 'Failed to load' })))
      .finally(() => setLoading((p) => ({ ...p, [key]: false })))
  }

  // Initial load of market datasets
  useEffect(() => {
    fetchAssets().then(setAssets).catch(() => {})
    fetchLiveMarket()
      .then((res) => {
        const m = {}
        for (const a of res.assets || []) m[a.symbol] = a
        setLiveMap(m)
        setHealth(res.health || [])
      })
      .catch(() => {})
    load('sectors', fetchSectors, setSectors)
    load('spreads', fetchSpreads, setSpreads)
    load('movers', () => fetchMovers(8), setMovers)
    load('scatter', () => fetchScatter(30), setScatter)
    load('corr', () => fetchCorrelations(30), setCorr)
    load('anomalies', () => fetchAnomalies({ limit: 30 }), setAnomalies)
    fetchAvailableForecasts().then(setAvailForecasts).catch(() => {})
  }, [])

  // Candles reload when pair / timeframe / exchange changes
  useEffect(() => {
    load(
      'candles',
      () => fetchCandles(selectedSymbol, candleTf, exchange, candleTf === '1m' ? 120 : 180),
      setCandles
    )
  }, [selectedSymbol, candleTf, exchange])

  // Forecast reloads when pair / forecastTf changes
  useEffect(() => {
    load('forecast', () => fetchForecast(selectedSymbol, forecastTf), setForecast)
  }, [selectedSymbol, forecastTf])

  // Live WebSocket stream with auto-reconnect.
  // On serverless deployments (same-origin `/api`), connect directly to Coinbase's
  // zero-auth public ticker WS so prices still tick live with zero server idle cost!
  useEffect(() => {
    let ws = null
    let closed = false
    let retryTimer = null
    let pollTimer = null

    const triggerFlash = (sym, dir) => {
      setFlashMap((prev) => ({ ...prev, [sym]: dir }))
      clearTimeout(flashTimers.current[sym])
      flashTimers.current[sym] = setTimeout(() => {
        setFlashMap((prev) => {
          const copy = { ...prev }
          delete copy[sym]
          return copy
        })
      }, 650)
    }

    const applyTick = (t) => {
      setLiveMap((prev) => {
        const cur = prev[t.symbol] || {}
        const oldPrice = cur.price
        if (oldPrice && t.exchange === 'coinbase' && t.price !== oldPrice) {
          triggerFlash(t.symbol, t.price > oldPrice ? 'up' : 'down')
        }
        const cbP = t.exchange === 'coinbase' ? t.price : cur.coinbase_price
        const krP = t.exchange === 'kraken' ? t.price : cur.kraken_price
        const diff = cbP && krP && krP > 0 ? ((cbP - krP) / krP) * 100 : cur.exchange_diff_pct
        const nextItem =
          t.exchange === 'coinbase' || !cur.price
            ? { ...cur, ...t, coinbase_price: cbP, kraken_price: krP, exchange_diff_pct: diff }
            : { ...cur, kraken_price: krP, exchange_diff_pct: diff }
        return { ...prev, [t.symbol]: nextItem }
      })
    }

    const connectDirectCoinbase = () => {
      if (closed || !assets.length) return
      setWsStatus('connecting')
      ws = new WebSocket('wss://ws-feed.exchange.coinbase.com')
      ws.onopen = () => {
        setWsStatus('live')
        ws.send(JSON.stringify({
          type: 'subscribe',
          product_ids: assets.map((a) => a.coinbase_id || a.symbol),
          channels: ['ticker'],
        }))
      }
      ws.onmessage = (ev) => {
        try {
          const m = JSON.parse(ev.data)
          if (m.type !== 'ticker' || !m.product_id || !m.price) return
          const price = Number(m.price)
          const open24 = Number(m.open_24h || 0)
          const chg = open24 > 0 ? ((price - open24) / open24) * 100 : undefined
          applyTick({
            symbol: m.product_id,
            exchange: 'coinbase',
            price,
            change_24h_pct: chg != null ? Number(chg.toFixed(2)) : undefined,
            volume_24h: m.volume_24h ? Number(m.volume_24h) : undefined,
            ts: m.time || new Date().toISOString(),
          })
        } catch {}
      }
      ws.onerror = () => ws?.close()
      ws.onclose = () => {
        if (closed) return
        setWsStatus('offline')
        retryTimer = setTimeout(connectDirectCoinbase, 3000)
      }
    }

    const connectBackendWs = () => {
      if (closed) return
      setWsStatus('connecting')
      ws = new WebSocket(`${WS_URL}/ws/live`)

      ws.onopen = () => setWsStatus('live')
      ws.onmessage = (ev) => {
        try {
          const msg = JSON.parse(ev.data)
          if (msg.type === 'snapshot' && Array.isArray(msg.data)) {
            setLiveMap((prev) => {
              const next = { ...prev }
              for (const t of msg.data) {
                const cur = next[t.symbol] || {}
                if (t.exchange === 'coinbase' || !cur.price) {
                  next[t.symbol] = {
                    ...cur,
                    ...t,
                    coinbase_price: t.exchange === 'coinbase' ? t.price : cur.coinbase_price,
                    kraken_price: t.exchange === 'kraken' ? t.price : cur.kraken_price,
                  }
                } else {
                  next[t.symbol] = { ...cur, kraken_price: t.price }
                }
              }
              return next
            })
          } else if (msg.type === 'tick' && msg.data) {
            applyTick(msg.data)
          } else if (msg.type === 'anomaly' && msg.data) {
            setAnomalies((prev) => [{ ...msg.data, isNew: true }, ...prev].slice(0, 40))
          }
        } catch {}
      }
      ws.onerror = () => ws?.close()
      ws.onclose = () => {
        if (closed) return
        setWsStatus('offline')
        retryTimer = setTimeout(connectBackendWs, 3000)
      }
    }

    if (IS_SAME_ORIGIN_API) {
      connectDirectCoinbase()
      // Light periodic refresh for Kraken comparison & persisted anomalies
      pollTimer = setInterval(() => {
        fetchLiveMarket()
          .then((res) => {
            setHealth(res.health || [])
            setLiveMap((prev) => {
              const next = { ...prev }
              for (const a of res.assets || []) {
                if (!next[a.symbol]) next[a.symbol] = a
                else if (a.kraken_price != null) next[a.symbol] = { ...next[a.symbol], kraken_price: a.kraken_price }
              }
              return next
            })
          })
          .catch(() => {})
      }, 30000)
    } else {
      connectBackendWs()
    }

    return () => {
      closed = true
      clearTimeout(retryTimer)
      clearInterval(pollTimer)
      ws?.close()
    }
  }, [assets])

  const sectorOptions = useMemo(
    () => ['All', ...new Set(assets.map((a) => a.category))],
    [assets]
  )

  const filteredAnomalies = useMemo(() => {
    if (anomFilter === 'all') return anomalies
    return anomalies.filter((a) => a.direction === anomFilter)
  }, [anomalies, anomFilter])

  const precomputedSet = useMemo(
    () => new Set(availForecasts.map((f) => `${f.symbol}:${f.timeframe}`)),
    [availForecasts]
  )

  const handleRunForecast = async () => {
    setFcRunning(true)
    try {
      const res = await triggerForecast(selectedSymbol, forecastTf, forecastTf === '1d' ? 14 : 24)
      setForecast(res)
      fetchAvailableForecasts().then(setAvailForecasts).catch(() => {})
    } catch {
      alert('Failed to run Prophet forecast.')
    } finally {
      setFcRunning(false)
    }
  }

  const handlePDF = async () => {
    setPdfLoading(true)
    try {
      await downloadPDF()
    } catch {
      alert('PDF export failed')
    } finally {
      setPdfLoading(false)
    }
  }

  return (
    <div className="space-y-5">
      {/* Toolbar */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-bold text-white">Live Crypto Market</h1>
          <p className="text-xs text-slate-400">
            30 pairs · 8 sectors · Dual-exchange stream (Coinbase &amp; Kraken)
            {health.length > 0 && (
              <span className="ml-2 text-slate-500">
                {health.map((h) => `${h.exchange}: ${h.ticks_per_min}/m`).join(' · ')}
              </span>
            )}
          </p>
        </div>
        <div className="flex items-center gap-2">
          {role === 'admin' && (
            <button onClick={handlePDF} disabled={pdfLoading} className="btn-secondary flex items-center gap-2 text-xs">
              <Download className="w-3.5 h-3.5" />
              {pdfLoading ? 'Generating…' : 'Export PDF'}
            </button>
          )}
        </div>
      </div>

      {/* Sector Filter Pills */}
      <div className="flex gap-1.5 overflow-x-auto pb-1 scrollbar-thin">
        {sectorOptions.map((sec) => (
          <button
            key={sec}
            onClick={() => setSelectedSector(sec)}
            className={`px-3 py-1 rounded-full text-xs font-medium whitespace-nowrap transition-colors border ${
              selectedSector === sec
                ? 'bg-blue-600 text-white border-blue-500'
                : 'bg-slate-900 text-slate-400 border-slate-800 hover:border-slate-600'
            }`}
          >
            {sec}
          </button>
        ))}
      </div>

      {/* Live WebSocket Ticker Strip */}
      <LiveTickerStrip
        assets={assets}
        liveMap={liveMap}
        flashMap={flashMap}
        wsStatus={wsStatus}
        selectedSymbol={selectedSymbol}
        onSelectSymbol={setSelectedSymbol}
        selectedSector={selectedSector}
      />

      {/* Price & Volume Chart (full width) */}
      <Card
        title={`${selectedSymbol} Price & USD Volume`}
        icon={Activity}
        badge={formatCryptoPrice(liveMap[selectedSymbol]?.price)}
        loading={loading.candles}
        error={errors.candles}
        right={
          <div className="flex flex-wrap items-center gap-2 text-xs">
            <select
              value={selectedSymbol}
              onChange={(e) => setSelectedSymbol(e.target.value)}
              className="input-field py-1 px-2 text-xs"
            >
              {assets.map((a) => (
                <option key={a.symbol} value={a.symbol}>
                  {a.symbol} ({a.category})
                </option>
              ))}
            </select>
            <div className="flex rounded-lg overflow-hidden border border-slate-700">
              {['1m', '1h', '1d'].map((tf) => (
                <button
                  key={tf}
                  onClick={() => setCandleTf(tf)}
                  className={`px-2.5 py-1 ${candleTf === tf ? 'bg-blue-600 text-white' : 'bg-slate-800 text-slate-400 hover:text-white'}`}
                >
                  {tf}
                </button>
              ))}
            </div>
            <div className="flex rounded-lg overflow-hidden border border-slate-700">
              {['coinbase', 'kraken'].map((ex) => (
                <button
                  key={ex}
                  onClick={() => setExchange(ex)}
                  className={`px-2.5 py-1 capitalize ${exchange === ex ? 'bg-slate-600 text-white' : 'bg-slate-800 text-slate-400 hover:text-white'}`}
                >
                  {ex}
                </button>
              ))}
            </div>
          </div>
        }
      >
        <PriceVolumeChart data={candles} />
      </Card>

      {/* Prophet Forecast vs. Actual (full width) */}
      <Card
        title={`Prophet Forecast vs. Actual — ${selectedSymbol}`}
        icon={BarChart2}
        badge={
          forecast?.mape_pct != null
            ? `MAPE ${forecast.mape_pct}%`
            : precomputedSet.has(`${selectedSymbol}:${forecastTf}`)
            ? 'ML'
            : 'On-Demand'
        }
        loading={loading.forecast}
        error={errors.forecast}
        right={
          <div className="flex items-center gap-2 text-xs">
            <div className="flex rounded-lg overflow-hidden border border-slate-700">
              {['1d', '1h'].map((tf) => (
                <button
                  key={tf}
                  onClick={() => setForecastTf(tf)}
                  className={`px-2.5 py-1 ${forecastTf === tf ? 'bg-emerald-600 text-white' : 'bg-slate-800 text-slate-400 hover:text-white'}`}
                >
                  {tf === '1d' ? '14d Horizon' : '24h Horizon'}
                </button>
              ))}
            </div>
            {role === 'admin' && (
              <button
                onClick={handleRunForecast}
                disabled={fcRunning}
                className="btn-secondary py-1 px-2.5 text-xs flex items-center gap-1"
              >
                <RefreshCw className={`w-3 h-3 ${fcRunning ? 'animate-spin' : ''}`} />
                {fcRunning ? 'Fitting…' : 'Run Forecast'}
              </button>
            )}
          </div>
        }
      >
        <ForecastActualChart data={forecast?.data || []} />
        <p className="text-[11px] text-slate-500">
          Solid blue: actual close · Amber dashed: Prophet historical fit (backtest) · Emerald dashed: future forecast · Shaded band: 80% confidence interval.
        </p>
      </Card>

      {/* Row: Sector Dominance | Exchange Spreads */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-5">
        <Card title="Sector Dominance (24h USD Volume)" icon={PieChart} loading={loading.sectors} error={errors.sectors}>
          <SectorDominanceChart data={sectors} />
        </Card>

        <Card title="Coinbase vs. Kraken Price Spread (%)" icon={Globe} loading={loading.spreads} error={errors.spreads}>
          <ExchangeSpreadChart data={spreads} />
          <p className="text-[11px] text-slate-500">Blue: Coinbase trades higher · Purple: Kraken trades higher.</p>
        </Card>
      </div>

      {/* Row: Volatility vs Return Scatter | Top Movers */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-5">
        <Card
          title="30d Volatility vs. Return (bubble = USD volume)"
          icon={Activity}
          loading={loading.scatter}
          error={errors.scatter}
        >
          <VolatilityScatterChart data={scatter} />
        </Card>

        <Card title="Market Movers (24h)" icon={Flame} loading={loading.movers} error={errors.movers}>
          <MoversTable movers={movers} tab={moverTab} setTab={setMoverTab} onSelect={setSelectedSymbol} />
        </Card>
      </div>

      {/* Correlation Heatmap */}
      <Card
        title="30-Day Daily Return Correlation Matrix"
        icon={Grid}
        badge="Heatmap"
        loading={loading.corr}
        error={errors.corr}
      >
        <CorrelationHeatmap data={corr} />
      </Card>

      {/* Anomaly Alerts Panel */}
      <Card
        title="Live & Historical Z-Score Anomalies"
        icon={AlertTriangle}
        badge={`${filteredAnomalies.length}`}
        loading={loading.anomalies}
        error={errors.anomalies}
        right={
          <div className="flex gap-1 text-xs">
            {['all', 'spike', 'drop'].map((f) => (
              <button
                key={f}
                onClick={() => setAnomFilter(f)}
                className={`px-2.5 py-1 rounded-md capitalize ${
                  anomFilter === f ? 'bg-amber-600 text-white' : 'bg-slate-800 text-slate-400 hover:text-white'
                }`}
              >
                {f}
              </button>
            ))}
          </div>
        }
      >
        <div className="overflow-x-auto max-h-72 overflow-y-auto scrollbar-thin">
          <table className="w-full text-xs">
            <thead className="sticky top-0 bg-slate-900">
              <tr className="text-slate-400 border-b border-slate-800">
                <th className="text-left py-2 pr-3">Asset</th>
                <th className="text-left py-2 pr-3">TF / Ex</th>
                <th className="text-left py-2 pr-3">Metric</th>
                <th className="text-right py-2 pr-3">Z-Score</th>
                <th className="text-right py-2 pr-3">Direction</th>
                <th className="text-right py-2">Time (UTC)</th>
              </tr>
            </thead>
            <tbody>
              {filteredAnomalies.map((a, idx) => (
                <tr
                  key={`${a.symbol}-${a.bucket_ts}-${a.metric}-${idx}`}
                  onClick={() => setSelectedSymbol(a.symbol)}
                  className="border-b border-slate-800/50 hover:bg-slate-800/40 cursor-pointer"
                >
                  <td className="py-1.5 pr-3 font-medium text-white">
                    {a.symbol}
                    {a.isNew && (
                      <span className="ml-1.5 text-[9px] bg-amber-600 text-white px-1.5 py-0.5 rounded-full animate-pulse">
                        NEW
                      </span>
                    )}
                  </td>
                  <td className="py-1.5 pr-3 text-slate-400">{a.timeframe} · {a.exchange}</td>
                  <td className="py-1.5 pr-3 text-slate-300 font-mono">{a.metric}</td>
                  <td className="py-1.5 pr-3 text-right font-mono text-slate-200">{a.z_score > 0 ? '+' : ''}{Number(a.z_score).toFixed(2)}σ</td>
                  <td className="py-1.5 pr-3 text-right">
                    <span className={a.direction === 'spike' ? 'badge-positive' : 'badge-negative'}>
                      {a.direction === 'spike' ? '▲ spike' : '▼ drop'}
                    </span>
                  </td>
                  <td className="py-1.5 text-right text-slate-500 tabular-nums">
                    {new Date(a.bucket_ts).toISOString().slice(0, 16).replace('T', ' ')}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Card>
    </div>
  )
}

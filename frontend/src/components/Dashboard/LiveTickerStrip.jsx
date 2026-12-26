import { useMemo } from 'react'
import { Radio, WifiOff } from 'lucide-react'

export function formatCryptoPrice(v) {
  if (v == null || Number.isNaN(Number(v))) return '—'
  const n = Number(v)
  if (n >= 1000) return `$${n.toLocaleString(undefined, { maximumFractionDigits: 2 })}`
  if (n >= 1) return `$${n.toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 4 })}`
  if (n >= 0.01) return `$${n.toFixed(4)}`
  return `$${n.toFixed(6)}`
}

export default function LiveTickerStrip({
  assets,
  liveMap,
  flashMap,
  wsStatus,
  selectedSymbol,
  onSelectSymbol,
  selectedSector,
}) {
  const visible = useMemo(() => {
    const list = selectedSector === 'All'
      ? assets
      : assets.filter((a) => a.category === selectedSector)
    return list
  }, [assets, selectedSector])

  const statusMeta = {
    live: { label: 'LIVE', cls: 'bg-emerald-900/50 text-emerald-400 border-emerald-800', dot: 'bg-emerald-400 animate-pulse' },
    connecting: { label: 'CONNECTING', cls: 'bg-amber-900/50 text-amber-400 border-amber-800', dot: 'bg-amber-400 animate-pulse' },
    offline: { label: 'OFFLINE', cls: 'bg-slate-800 text-slate-400 border-slate-700', dot: 'bg-slate-500' },
  }[wsStatus] || { label: 'CONNECTING', cls: 'bg-amber-900/50 text-amber-400 border-amber-800', dot: 'bg-amber-400' }

  return (
    <div className="bg-slate-900/80 border border-slate-800 rounded-xl p-3">
      <div className="flex items-center justify-between mb-2 px-1">
        <div className="flex items-center gap-2">
          <span className={`inline-flex items-center gap-1.5 text-[10px] font-semibold px-2 py-0.5 rounded-full border ${statusMeta.cls}`}>
            {wsStatus === 'offline' ? (
              <WifiOff className="w-3 h-3" />
            ) : (
              <span className={`w-1.5 h-1.5 rounded-full ${statusMeta.dot}`} />
            )}
            {statusMeta.label}
          </span>
          <span className="text-xs text-slate-400 flex items-center gap-1">
            <Radio className="w-3 h-3 text-blue-400" />
            Coinbase &amp; Kraken ticker stream · {visible.length} pairs
          </span>
        </div>
        <span className="text-[11px] text-slate-500 hidden md:inline">Click any pair to inspect &amp; forecast</span>
      </div>

      <div className="flex gap-2 overflow-x-auto pb-1 scrollbar-thin">
        {visible.map((a) => {
          const tick = liveMap[a.symbol] || {}
          const chg = tick.change_24h_pct
          const isUp = (chg ?? 0) >= 0
          const flash = flashMap[a.symbol]
          const isSelected = a.symbol === selectedSymbol
          return (
            <button
              key={a.symbol}
              onClick={() => onSelectSymbol(a.symbol)}
              className={`flex-shrink-0 text-left rounded-lg border px-3 py-2 min-w-[132px] transition-colors ${
                flash === 'up' ? 'tick-up' : flash === 'down' ? 'tick-down' : ''
              } ${
                isSelected
                  ? 'bg-blue-950/50 border-blue-500'
                  : 'bg-slate-900 border-slate-800 hover:border-slate-600'
              }`}
            >
              <div className="flex items-center justify-between gap-2">
                <span className="text-xs font-bold text-white">{a.base_currency}</span>
                <span className="text-[9px] text-slate-500 truncate">{a.category}</span>
              </div>
              <div className="text-sm font-semibold text-slate-100 mt-0.5 tabular-nums">
                {formatCryptoPrice(tick.price)}
              </div>
              <div className="flex items-center justify-between mt-0.5 text-[10px] tabular-nums">
                <span className={chg == null ? 'text-slate-500' : isUp ? 'text-emerald-400' : 'text-red-400'}>
                  {chg == null ? '—' : `${isUp ? '+' : ''}${Number(chg).toFixed(2)}%`}
                </span>
                {tick.exchange_diff_pct != null && (
                  <span className="text-slate-500" title="Coinbase vs Kraken % diff">
                    Δ{Math.abs(tick.exchange_diff_pct).toFixed(2)}%
                  </span>
                )}
              </div>
            </button>
          )
        })}
      </div>
    </div>
  )
}

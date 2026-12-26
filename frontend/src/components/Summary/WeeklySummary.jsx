import { useEffect, useState } from 'react'
import { fetchMarketSummary } from '../../api/client'
import { Sparkles, TrendingUp, TrendingDown, AlertTriangle, RefreshCw } from 'lucide-react'

function MetricPill({ label, value, sub, tone }) {
  const toneClass =
    tone === 'up' ? 'text-emerald-400' : tone === 'down' ? 'text-red-400' : 'text-slate-400'
  return (
    <div className="bg-slate-800/80 border border-slate-700/60 rounded-lg px-4 py-3 flex flex-col gap-0.5">
      <span className="text-[11px] text-slate-400 uppercase tracking-wider">{label}</span>
      <span className="text-lg font-bold text-white tabular-nums">{value}</span>
      {sub && (
        <span className={`text-xs flex items-center gap-1 tabular-nums ${toneClass}`}>
          {tone === 'up' && <TrendingUp className="w-3 h-3" />}
          {tone === 'down' && <TrendingDown className="w-3 h-3" />}
          {sub}
        </span>
      )}
    </div>
  )
}

export default function WeeklySummary() {
  const [data, setData] = useState(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')

  const load = async () => {
    setLoading(true)
    setError('')
    try {
      const res = await fetchMarketSummary()
      setData(res)
    } catch {
      setError('Could not load live market AI summary.')
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    load()
  }, [])

  if (loading) {
    return (
      <div className="card animate-pulse">
        <div className="h-4 bg-slate-800 rounded w-48 mb-3" />
        <div className="h-3 bg-slate-800 rounded w-full mb-2" />
        <div className="h-3 bg-slate-800 rounded w-4/5" />
      </div>
    )
  }

  if (error) {
    return (
      <div className="card border-red-800 bg-red-900/10 flex items-center justify-between">
        <p className="text-red-400 text-sm">{error}</p>
        <button onClick={load} className="btn-secondary text-xs py-1 px-2.5">Retry</button>
      </div>
    )
  }

  const m = data?.metrics || {}
  const gainer = m.top_gainer
  const loser = m.top_loser
  const sector = m.leading_sector
  const volM = (m.total_volume_24h_usd || 0) / 1_000_000

  return (
    <div className="card">
      <div className="flex items-center justify-between mb-3">
        <div className="flex items-center gap-2">
          <Sparkles className="w-4 h-4 text-blue-400" />
          <h2 className="font-semibold text-white text-sm">Live Market AI Summary</h2>
          <span className="text-[11px] bg-blue-900/50 text-blue-400 border border-blue-800 px-2 py-0.5 rounded-full">
            Groq · 24h
          </span>
        </div>
        <button onClick={load} className="text-slate-500 hover:text-slate-300 transition-colors" title="Refresh">
          <RefreshCw className="w-4 h-4" />
        </button>
      </div>

      <p className="text-slate-300 text-sm leading-relaxed mb-4">{data?.summary}</p>

      <div className="grid grid-cols-2 lg:grid-cols-4 gap-3 mb-3">
        <MetricPill
          label="24h USD Volume"
          value={`$${volM >= 1000 ? `${(volM / 1000).toFixed(2)}B` : `${volM.toFixed(1)}M`}`}
          sub={`${m.tracked_pairs || 30} tracked pairs`}
        />
        <MetricPill
          label="Leading Sector"
          value={sector?.category || '—'}
          sub={sector ? `${sector.volume_share_pct}% volume share` : undefined}
        />
        <MetricPill
          label="Top Gainer (24h)"
          value={gainer ? gainer.symbol.replace('-USD', '') : '—'}
          sub={gainer ? `${gainer.change_24h_pct >= 0 ? '+' : ''}${gainer.change_24h_pct}%` : undefined}
          tone={gainer && gainer.change_24h_pct >= 0 ? 'up' : 'down'}
        />
        <MetricPill
          label="Top Loser (24h)"
          value={loser ? loser.symbol.replace('-USD', '') : '—'}
          sub={loser ? `${loser.change_24h_pct >= 0 ? '+' : ''}${loser.change_24h_pct}%` : undefined}
          tone={loser && loser.change_24h_pct >= 0 ? 'up' : 'down'}
        />
      </div>

      {data?.anomalies?.length > 0 && (
        <div className="border-t border-slate-800 pt-2.5 flex flex-wrap items-center gap-2">
          <span className="text-xs font-medium text-amber-400 flex items-center gap-1 mr-1">
            <AlertTriangle className="w-3 h-3" />
            Recent spikes:
          </span>
          {data.anomalies.slice(0, 4).map((a, i) => (
            <span
              key={`${a.symbol}-${a.bucket_ts}-${i}`}
              className={`text-[11px] px-2 py-0.5 rounded-full border ${
                a.direction === 'spike'
                  ? 'bg-emerald-900/30 text-emerald-400 border-emerald-800'
                  : 'bg-red-900/30 text-red-400 border-red-800'
              }`}
            >
              {a.symbol.replace('-USD', '')} {a.timeframe} {a.direction === 'spike' ? '▲' : '▼'} {Math.abs(a.z_score).toFixed(1)}σ
            </span>
          ))}
        </div>
      )}
    </div>
  )
}

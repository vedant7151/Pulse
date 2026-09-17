import { useEffect, useState } from 'react'
import { fetchWeeklySummary } from '../../api/client'
import { Sparkles, TrendingUp, TrendingDown, AlertTriangle, RefreshCw } from 'lucide-react'

function MetricPill({ label, value, trend }) {
  const isUp = trend > 0
  return (
    <div className="bg-slate-800 rounded-lg px-4 py-3 flex flex-col gap-1">
      <span className="text-xs text-slate-400 uppercase tracking-wider">{label}</span>
      <span className="text-xl font-bold text-white">{value}</span>
      {trend !== undefined && (
        <span className={`text-xs flex items-center gap-1 ${isUp ? 'text-emerald-400' : 'text-red-400'}`}>
          {isUp ? <TrendingUp className="w-3 h-3" /> : <TrendingDown className="w-3 h-3" />}
          {isUp ? '+' : ''}{trend}% vs prior week
        </span>
      )}
    </div>
  )
}

export default function WeeklySummary() {
  const [data, setData]     = useState(null)
  const [loading, setLoading] = useState(true)
  const [error, setError]   = useState('')

  const load = async () => {
    setLoading(true)
    setError('')
    try {
      const res = await fetchWeeklySummary()
      setData(res)
    } catch {
      setError('Could not load weekly summary.')
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => { load() }, [])

  if (loading) return (
    <div className="card animate-pulse">
      <div className="h-4 bg-slate-800 rounded w-40 mb-4" />
      <div className="h-3 bg-slate-800 rounded w-full mb-2" />
      <div className="h-3 bg-slate-800 rounded w-4/5" />
    </div>
  )

  if (error) return (
    <div className="card border-red-800 bg-red-900/10">
      <p className="text-red-400 text-sm">{error}</p>
    </div>
  )

  const m = data?.metrics || {}
  return (
    <div className="card">
      <div className="flex items-center justify-between mb-4">
        <div className="flex items-center gap-2">
          <Sparkles className="w-5 h-5 text-blue-400" />
          <h2 className="font-semibold text-white">Weekly Executive Summary</h2>
          <span className="text-xs bg-blue-900/50 text-blue-400 border border-blue-800 px-2 py-0.5 rounded-full">AI</span>
        </div>
        <button onClick={load} className="text-slate-500 hover:text-slate-300 transition-colors" title="Refresh">
          <RefreshCw className="w-4 h-4" />
        </button>
      </div>

      <p className="text-slate-300 text-sm leading-relaxed mb-5">{data?.summary}</p>

      {/* Key metrics pills */}
      <div className="grid grid-cols-2 md:grid-cols-4 gap-3 mb-4">
        <MetricPill
          label="7-Day Revenue"
          value={`$${(m.last_7_days_revenue || 0).toLocaleString('en-US', { maximumFractionDigits: 0 })}`}
          trend={m.wow_growth_pct}
        />
        <MetricPill
          label="7-Day Orders"
          value={(m.last_7_days_orders || 0).toLocaleString()}
        />
        <MetricPill
          label="Top Region"
          value={m.top_region?.region || '—'}
        />
        <MetricPill
          label="Top Category"
          value={m.top_category?.category || '—'}
        />
      </div>

      {/* Anomaly alerts */}
      {data?.anomalies?.length > 0 && (
        <div className="border-t border-slate-800 pt-3">
          <p className="text-xs font-medium text-amber-400 flex items-center gap-1 mb-2">
            <AlertTriangle className="w-3 h-3" />
            {data.anomalies.length} anomalous week{data.anomalies.length > 1 ? 's' : ''} detected
          </p>
          <div className="flex flex-wrap gap-2">
            {data.anomalies.slice(0, 3).map((a) => (
              <span key={a.week} className={`text-xs px-2 py-1 rounded-full border ${
                a.direction === 'spike'
                  ? 'bg-emerald-900/30 text-emerald-400 border-emerald-800'
                  : 'bg-red-900/30 text-red-400 border-red-800'
              }`}>
                {a.week} {a.direction === 'spike' ? '▲' : '▼'} {Math.abs(a.z_score).toFixed(1)}σ
              </span>
            ))}
          </div>
        </div>
      )}
    </div>
  )
}

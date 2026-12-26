import {
  Area, AreaChart, Bar, BarChart, CartesianGrid, Cell, ComposedChart,
  Legend, Line, Pie, PieChart, ReferenceLine, ResponsiveContainer,
  Scatter, ScatterChart, Tooltip, XAxis, YAxis, ZAxis,
} from 'recharts'
import { formatCryptoPrice } from './LiveTickerStrip'

export const SECTOR_COLORS = {
  'Layer 1': '#3b82f6',
  'DeFi': '#8b5cf6',
  'Meme': '#f59e0b',
  'Payments': '#10b981',
  'Layer 2': '#06b6d4',
  'AI & DePIN': '#ec4899',
  'Gaming': '#f97316',
  'Stablecoin': '#64748b',
}

const fmtUsd = (v) => {
  const n = Number(v || 0)
  if (Math.abs(n) >= 1_000_000_000) return `$${(n / 1_000_000_000).toFixed(2)}B`
  if (Math.abs(n) >= 1_000_000) return `$${(n / 1_000_000).toFixed(1)}M`
  if (Math.abs(n) >= 1_000) return `$${(n / 1_000).toFixed(0)}k`
  return `$${n.toFixed(0)}`
}

const TooltipBox = {
  contentStyle: {
    backgroundColor: '#0f172a',
    border: '1px solid #334155',
    borderRadius: '8px',
    color: '#f1f5f9',
    fontSize: '12px',
  },
}

// ── 1. Price + Volume Composed Chart ──────────────────────────────────────────
function PriceTooltip({ active, payload }) {
  if (!active || !payload?.length) return null
  const d = payload[0].payload
  return (
    <div className="bg-slate-950/95 border border-slate-700 rounded-lg px-3 py-2 text-xs shadow-lg">
      <p className="text-slate-300 font-medium mb-1">{d.label}</p>
      <p className="text-slate-400">Open <span className="float-right ml-5 text-slate-200">{formatCryptoPrice(d.open)}</span></p>
      <p className="text-slate-400">High <span className="float-right ml-5 text-emerald-400">{formatCryptoPrice(d.high)}</span></p>
      <p className="text-slate-400">Low <span className="float-right ml-5 text-red-400">{formatCryptoPrice(d.low)}</span></p>
      <p className="text-slate-400">Close <span className="float-right ml-5 text-sky-300 font-semibold">{formatCryptoPrice(d.close)}</span></p>
      <p className="text-slate-400 mt-1 pt-1 border-t border-slate-800">
        Vol (USD) <span className="float-right ml-5 text-slate-200">{fmtUsd(d.quote_volume)}</span>
      </p>
      {d.spread_avg != null && (
        <p className="text-slate-500">Spread <span className="float-right ml-5">{d.spread_avg.toFixed(4)}%</span></p>
      )}
    </div>
  )
}

export function PriceVolumeChart({ data }) {
  if (!data?.length) return <p className="text-xs text-slate-500 py-16 text-center">No candle data</p>
  return (
    <ResponsiveContainer width="100%" height={290}>
      <ComposedChart data={data} margin={{ top: 8, right: 8, bottom: 0, left: 0 }}>
        <defs>
          <linearGradient id="priceGrad" x1="0" y1="0" x2="0" y2="1">
            <stop offset="5%" stopColor="#38bdf8" stopOpacity={0.35} />
            <stop offset="95%" stopColor="#38bdf8" stopOpacity={0.0} />
          </linearGradient>
        </defs>
        <CartesianGrid strokeDasharray="3 3" stroke="#1e293b" vertical={false} />
        <XAxis dataKey="label" tick={{ fill: '#64748b', fontSize: 10 }} tickLine={false} minTickGap={35} />
        <YAxis
          yAxisId="price"
          domain={['auto', 'auto']}
          tickFormatter={(v) => formatCryptoPrice(v)}
          tick={{ fill: '#64748b', fontSize: 10 }}
          tickLine={false}
          axisLine={false}
          width={76}
        />
        <YAxis
          yAxisId="vol"
          orientation="right"
          tickFormatter={fmtUsd}
          tick={{ fill: '#475569', fontSize: 9 }}
          tickLine={false}
          axisLine={false}
          width={52}
        />
        <Tooltip content={<PriceTooltip />} />
        <Bar yAxisId="vol" dataKey="quote_volume" fill="#334155" opacity={0.55} radius={[2, 2, 0, 0]} name="USD Volume" />
        <Area
          yAxisId="price"
          type="monotone"
          dataKey="close"
          stroke="#38bdf8"
          strokeWidth={2}
          fill="url(#priceGrad)"
          dot={false}
          activeDot={{ r: 4, fill: '#38bdf8' }}
          name="Close Price"
        />
      </ComposedChart>
    </ResponsiveContainer>
  )
}

// ── 2. Sector Dominance Donut ─────────────────────────────────────────────────
export function SectorDominanceChart({ data }) {
  if (!data?.length) return <p className="text-xs text-slate-500 py-16 text-center">No sector data</p>
  return (
    <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 items-center">
      <ResponsiveContainer width="100%" height={230}>
        <PieChart>
          <Pie
            data={data}
            dataKey="total_volume_24h"
            nameKey="category"
            innerRadius={56}
            outerRadius={92}
            paddingAngle={2}
            stroke="#0f172a"
            strokeWidth={2}
          >
            {data.map((entry) => (
              <Cell key={entry.category} fill={SECTOR_COLORS[entry.category] || '#64748b'} />
            ))}
          </Pie>
          <Tooltip
            {...TooltipBox}
            formatter={(val, name, item) => [`${fmtUsd(val)} (${item.payload.volume_share_pct}%)`, name]}
          />
        </PieChart>
      </ResponsiveContainer>
      <div className="space-y-1.5 text-xs pr-1">
        {data.map((s) => (
          <div key={s.category} className="flex items-center justify-between gap-2 py-0.5">
            <div className="flex items-center gap-2 min-w-0">
              <span
                className="w-2.5 h-2.5 rounded-sm flex-shrink-0"
                style={{ backgroundColor: SECTOR_COLORS[s.category] || '#64748b' }}
              />
              <span className="text-slate-200 truncate">{s.category}</span>
              <span className="text-[10px] text-slate-500">({s.pair_count})</span>
            </div>
            <div className="flex items-center gap-2 flex-shrink-0 tabular-nums">
              <span className="text-slate-300">{s.volume_share_pct}%</span>
              <span className={s.avg_change_24h_pct >= 0 ? 'text-emerald-400 w-12 text-right' : 'text-red-400 w-12 text-right'}>
                {s.avg_change_24h_pct >= 0 ? '+' : ''}{s.avg_change_24h_pct.toFixed(1)}%
              </span>
            </div>
          </div>
        ))}
      </div>
    </div>
  )
}

// ── 3. Cross-Exchange Spread Bar Chart (Coinbase vs Kraken) ──────────────────
export function ExchangeSpreadChart({ data }) {
  const top = (data || []).slice(0, 12)
  if (!top.length) return <p className="text-xs text-slate-500 py-16 text-center">No spread data</p>
  return (
    <ResponsiveContainer width="100%" height={240}>
      <BarChart data={top} layout="vertical" margin={{ top: 2, right: 20, bottom: 0, left: 6 }}>
        <CartesianGrid strokeDasharray="3 3" stroke="#1e293b" horizontal={false} />
        <XAxis
          type="number"
          tickFormatter={(v) => `${v > 0 ? '+' : ''}${v.toFixed(2)}%`}
          tick={{ fill: '#64748b', fontSize: 10 }}
          tickLine={false}
        />
        <YAxis
          type="category"
          dataKey="symbol"
          tickFormatter={(s) => s.replace('-USD', '')}
          tick={{ fill: '#94a3b8', fontSize: 10 }}
          tickLine={false}
          width={56}
        />
        <ReferenceLine x={0} stroke="#475569" />
        <Tooltip
          {...TooltipBox}
          formatter={(v, _n, item) => [
            `${v > 0 ? '+' : ''}${Number(v).toFixed(4)}% (CB ${formatCryptoPrice(item.payload.coinbase_price)} vs KR ${formatCryptoPrice(item.payload.kraken_price)})`,
            'CB − KR',
          ]}
        />
        <Bar dataKey="diff_pct" radius={[0, 3, 3, 0]}>
          {top.map((d) => (
            <Cell key={d.symbol} fill={d.diff_pct >= 0 ? '#3b82f6' : '#a855f7'} />
          ))}
        </Bar>
      </BarChart>
    </ResponsiveContainer>
  )
}

// ── 4. Volatility vs Return Bubble Scatter ────────────────────────────────────
function ScatterTooltip({ active, payload }) {
  if (!active || !payload?.length) return null
  const d = payload[0].payload
  return (
    <div className="bg-slate-950/95 border border-slate-700 rounded-lg px-3 py-2 text-xs shadow-lg">
      <p className="font-semibold text-white">{d.symbol} <span className="text-slate-400 font-normal">· {d.category}</span></p>
      <p className="text-slate-400 mt-1">30d Volatility <span className="float-right ml-5 text-slate-200">{d.volatility_pct}%</span></p>
      <p className="text-slate-400">30d Return <span className={`float-right ml-5 ${d.return_pct >= 0 ? 'text-emerald-400' : 'text-red-400'}`}>{d.return_pct > 0 ? '+' : ''}{d.return_pct}%</span></p>
      <p className="text-slate-400">Avg Daily Vol <span className="float-right ml-5 text-slate-200">{fmtUsd(d.avg_daily_volume)}</span></p>
    </div>
  )
}

export function VolatilityScatterChart({ data }) {
  if (!data?.length) return <p className="text-xs text-slate-500 py-16 text-center">No scatter data</p>
  return (
    <ResponsiveContainer width="100%" height={260}>
      <ScatterChart margin={{ top: 10, right: 16, bottom: 8, left: 0 }}>
        <CartesianGrid strokeDasharray="3 3" stroke="#1e293b" />
        <XAxis
          type="number"
          dataKey="volatility_pct"
          name="Volatility"
          unit="%"
          tick={{ fill: '#64748b', fontSize: 10 }}
          label={{ value: 'Daily Volatility %', position: 'insideBottom', offset: -4, fill: '#64748b', fontSize: 10 }}
        />
        <YAxis
          type="number"
          dataKey="return_pct"
          name="Return"
          unit="%"
          tick={{ fill: '#64748b', fontSize: 10 }}
          width={48}
        />
        <ZAxis type="number" dataKey="avg_daily_volume" range={[45, 520]} name="Daily Volume" />
        <ReferenceLine y={0} stroke="#475569" strokeDasharray="4 4" />
        <Tooltip content={<ScatterTooltip />} cursor={{ strokeDasharray: '3 3', stroke: '#475569' }} />
        <Scatter data={data}>
          {data.map((d) => (
            <Cell
              key={d.symbol}
              fill={SECTOR_COLORS[d.category] || '#38bdf8'}
              fillOpacity={0.78}
              stroke="#0f172a"
              strokeWidth={1}
            />
          ))}
        </Scatter>
      </ScatterChart>
    </ResponsiveContainer>
  )
}

// ── 5. Correlation Matrix Heatmap ─────────────────────────────────────────────
function corrColor(val) {
  if (val >= 0.85) return 'bg-emerald-500/80 text-white'
  if (val >= 0.65) return 'bg-emerald-600/60 text-emerald-50'
  if (val >= 0.4) return 'bg-emerald-800/50 text-emerald-100'
  if (val >= 0.15) return 'bg-slate-700/60 text-slate-200'
  if (val > -0.15) return 'bg-slate-800/80 text-slate-400'
  if (val > -0.4) return 'bg-rose-900/60 text-rose-100'
  return 'bg-rose-600/75 text-white'
}

export function CorrelationHeatmap({ data }) {
  const syms = data?.symbols || []
  const matrix = data?.matrix || []
  if (!syms.length) return <p className="text-xs text-slate-500 py-12 text-center">No correlation data</p>
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-[11px] border-separate border-spacing-1">
        <thead>
          <tr>
            <th className="w-16" />
            {syms.map((s) => (
              <th key={s} className="text-slate-400 font-medium py-1 text-center">
                {s.replace('-USD', '')}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {syms.map((rowSym, i) => (
            <tr key={rowSym}>
              <td className="text-slate-400 font-medium pr-2 text-right whitespace-nowrap">
                {rowSym.replace('-USD', '')}
              </td>
              {matrix[i].map((val, j) => (
                <td
                  key={`${rowSym}-${syms[j]}`}
                  title={`${rowSym} vs ${syms[j]}: ${val.toFixed(3)}`}
                  className={`rounded text-center py-2 px-1 font-mono transition-transform hover:scale-105 ${corrColor(val)}`}
                >
                  {val.toFixed(2)}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

// ── 6. Prophet Forecast vs. Actual Chart ──────────────────────────────────────
function ForecastTooltip({ active, payload, label }) {
  if (!active || !payload?.length) return null
  const d = payload[0].payload
  return (
    <div className="bg-slate-950/95 border border-slate-700 rounded-lg px-3 py-2.5 text-xs shadow-lg">
      <p className="text-slate-300 font-medium mb-1.5">{label}</p>
      {d.actual != null && (
        <p className="text-sky-300">Actual <span className="float-right ml-6 font-medium">{formatCryptoPrice(d.actual)}</span></p>
      )}
      {d.histFit != null && (
        <p className="text-amber-300">Prophet Fit <span className="float-right ml-6 font-medium">{formatCryptoPrice(d.histFit)}</span></p>
      )}
      {d.futureForecast != null && (
        <p className="text-emerald-300">Forecast <span className="float-right ml-6 font-medium">{formatCryptoPrice(d.futureForecast)}</span></p>
      )}
      {d.lower != null && d.upper != null && (
        <p className="text-slate-500 mt-1 pt-1 border-t border-slate-800">
          80% band <span className="float-right ml-6">{formatCryptoPrice(d.lower)} – {formatCryptoPrice(d.upper)}</span>
        </p>
      )}
    </div>
  )
}

export function ForecastActualChart({ data }) {
  if (!data?.length) {
    return (
      <p className="text-xs text-slate-500 py-16 text-center">
        No precomputed forecast yet for this pair. Admins can click &ldquo;Run Forecast&rdquo; above.
      </p>
    )
  }
  const lastActual = [...data].reverse().find((d) => !d.is_forecast)
  const splitLabel = lastActual?.label

  const chartData = data.map((d, i) => {
    const isFuture = Boolean(d.is_forecast)
    const isBridge = !isFuture && data[i + 1]?.is_forecast
    return {
      label: d.label,
      actual: isFuture ? null : d.actual,
      histFit: !isFuture && d.forecast != null ? d.forecast : null,
      futureForecast: isFuture || isBridge ? d.forecast : null,
      range: isFuture || isBridge ? [Math.max(0, d.lower ?? 0), d.upper ?? 0] : null,
      lower: d.lower,
      upper: d.upper,
    }
  })

  return (
    <ResponsiveContainer width="100%" height={300}>
      <ComposedChart data={chartData} margin={{ top: 10, right: 12, bottom: 4, left: 4 }}>
        <defs>
          <linearGradient id="fcBand" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stopColor="#34d399" stopOpacity={0.28} />
            <stop offset="100%" stopColor="#34d399" stopOpacity={0.04} />
          </linearGradient>
        </defs>
        <CartesianGrid strokeDasharray="3 3" stroke="#1e293b" vertical={false} />
        <XAxis dataKey="label" tick={{ fill: '#64748b', fontSize: 10 }} tickLine={false} minTickGap={32} />
        <YAxis
          domain={['auto', 'auto']}
          tickFormatter={(v) => formatCryptoPrice(v)}
          tick={{ fill: '#64748b', fontSize: 10 }}
          tickLine={false}
          axisLine={false}
          width={78}
        />
        <Tooltip content={<ForecastTooltip />} />
        <Legend wrapperStyle={{ fontSize: '11px', color: '#94a3b8', paddingTop: 6 }} iconType="plainline" />
        {splitLabel && (
          <ReferenceLine
            x={splitLabel}
            stroke="#475569"
            strokeDasharray="4 4"
            label={{ value: 'Now → Forecast', fill: '#94a3b8', fontSize: 10, position: 'insideTopRight' }}
          />
        )}
        <Area type="monotone" dataKey="range" stroke="none" fill="url(#fcBand)" name="80% confidence" legendType="square" />
        <Line type="monotone" dataKey="actual" stroke="#38bdf8" strokeWidth={2.5} dot={false} name="Actual close" connectNulls={false} />
        <Line type="monotone" dataKey="histFit" stroke="#f59e0b" strokeWidth={1.75} strokeDasharray="3 3" dot={false} name="Prophet fit (backtest)" connectNulls={false} />
        <Line type="monotone" dataKey="futureForecast" stroke="#34d399" strokeWidth={2.2} strokeDasharray="6 4" dot={false} name="Future forecast" connectNulls={false} />
      </ComposedChart>
    </ResponsiveContainer>
  )
}

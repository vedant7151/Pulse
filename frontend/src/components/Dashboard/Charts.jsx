import {
  AreaChart, Area, BarChart, Bar, XAxis, YAxis, CartesianGrid,
  Tooltip, ResponsiveContainer, Cell, Legend, LineChart, Line, ReferenceLine,
  ComposedChart,
} from 'recharts'

const COLORS = ['#3b82f6', '#8b5cf6', '#10b981', '#f59e0b', '#ef4444', '#06b6d4']

const fmt = (v) =>
  v >= 1_000_000
    ? `$${(v / 1_000_000).toFixed(1)}M`
    : v >= 1_000
    ? `$${(v / 1_000).toFixed(0)}k`
    : `$${v}`

const TooltipStyle = {
  contentStyle: {
    backgroundColor: '#0f172a',
    border: '1px solid #334155',
    borderRadius: '8px',
    color: '#f1f5f9',
    fontSize: '12px',
  },
}

// ── Monthly Revenue Area Chart ─────────────────────────────────────────────────
export function MonthlyRevenueChart({ data }) {
  return (
    <ResponsiveContainer width="100%" height={240}>
      <AreaChart data={data} margin={{ top: 4, right: 8, bottom: 0, left: 0 }}>
        <defs>
          <linearGradient id="revGrad" x1="0" y1="0" x2="0" y2="1">
            <stop offset="5%" stopColor="#3b82f6" stopOpacity={0.3} />
            <stop offset="95%" stopColor="#3b82f6" stopOpacity={0} />
          </linearGradient>
        </defs>
        <CartesianGrid strokeDasharray="3 3" stroke="#1e293b" />
        <XAxis dataKey="month" tick={{ fill: '#64748b', fontSize: 10 }} tickLine={false} />
        <YAxis tickFormatter={fmt} tick={{ fill: '#64748b', fontSize: 10 }} tickLine={false} axisLine={false} />
        <Tooltip {...TooltipStyle} formatter={(v) => [fmt(v), 'Revenue']} />
        <Area type="monotone" dataKey="revenue" stroke="#3b82f6" strokeWidth={2} fill="url(#revGrad)" dot={false} />
      </AreaChart>
    </ResponsiveContainer>
  )
}

// ── Region Bar Chart ───────────────────────────────────────────────────────────
export function RegionChart({ data }) {
  return (
    <ResponsiveContainer width="100%" height={240}>
      <BarChart data={data} margin={{ top: 4, right: 8, bottom: 0, left: 0 }}>
        <CartesianGrid strokeDasharray="3 3" stroke="#1e293b" vertical={false} />
        <XAxis dataKey="region" tick={{ fill: '#64748b', fontSize: 11 }} tickLine={false} />
        <YAxis tickFormatter={fmt} tick={{ fill: '#64748b', fontSize: 10 }} tickLine={false} axisLine={false} />
        <Tooltip {...TooltipStyle} formatter={(v) => [fmt(v), 'Sales']} />
        <Bar dataKey="sales" radius={[4, 4, 0, 0]}>
          {data.map((_, i) => (
            <Cell key={i} fill={COLORS[i % COLORS.length]} />
          ))}
        </Bar>
      </BarChart>
    </ResponsiveContainer>
  )
}

// ── Top Products Horizontal Bar Chart ─────────────────────────────────────────
export function TopProductsChart({ data }) {
  const short = data.map((d) => ({
    ...d,
    short_name: d.product_name.length > 30 ? d.product_name.slice(0, 28) + '…' : d.product_name,
  }))
  return (
    <ResponsiveContainer width="100%" height={280}>
      <BarChart data={short} layout="vertical" margin={{ top: 0, right: 16, bottom: 0, left: 0 }}>
        <CartesianGrid strokeDasharray="3 3" stroke="#1e293b" horizontal={false} />
        <XAxis type="number" tickFormatter={fmt} tick={{ fill: '#64748b', fontSize: 10 }} tickLine={false} axisLine={false} />
        <YAxis type="category" dataKey="short_name" tick={{ fill: '#94a3b8', fontSize: 10 }} tickLine={false} width={160} />
        <Tooltip {...TooltipStyle} formatter={(v) => [fmt(v), 'Revenue']} />
        <Bar dataKey="total_sales" fill="#8b5cf6" radius={[0, 4, 4, 0]} />
      </BarChart>
    </ResponsiveContainer>
  )
}

// ── MoM Growth Line Chart ─────────────────────────────────────────────────────
export function MomGrowthChart({ data }) {
  const filtered = data.filter((d) => d.mom_growth_pct !== null)
  return (
    <ResponsiveContainer width="100%" height={240}>
      <LineChart data={filtered} margin={{ top: 4, right: 8, bottom: 0, left: 0 }}>
        <CartesianGrid strokeDasharray="3 3" stroke="#1e293b" />
        <XAxis dataKey="month" tick={{ fill: '#64748b', fontSize: 10 }} tickLine={false} />
        <YAxis tickFormatter={(v) => `${v}%`} tick={{ fill: '#64748b', fontSize: 10 }} tickLine={false} axisLine={false} />
        <Tooltip {...TooltipStyle} formatter={(v) => [`${v?.toFixed(1)}%`, 'MoM Growth']} />
        <ReferenceLine y={0} stroke="#475569" strokeDasharray="4 4" />
        <Line
          type="monotone"
          dataKey="mom_growth_pct"
          stroke="#10b981"
          strokeWidth={2}
          dot={false}
          activeDot={{ r: 4, fill: '#10b981' }}
        />
      </LineChart>
    </ResponsiveContainer>
  )
}

function ForecastTooltip({ active, payload, label }) {
  if (!active || !payload?.length) return null
  const d = payload[0].payload
  return (
    <div className="bg-slate-950/95 border border-slate-700 rounded-lg px-3 py-2.5 text-xs shadow-lg">
      <p className="text-slate-300 font-medium mb-1.5">{label}</p>
      {d.actual != null && (
        <p className="text-sky-300">Actual <span className="float-right ml-6 font-medium">{fmt(d.actual)}</span></p>
      )}
      {d.forecast != null && (
        <p className="text-emerald-300">Forecast <span className="float-right ml-6 font-medium">{fmt(d.forecast)}</span></p>
      )}
      {d.lower != null && d.upper != null && (
        <p className="text-slate-500 mt-1">80% range <span className="float-right ml-6">{fmt(d.lower)} – {fmt(d.upper)}</span></p>
      )}
    </div>
  )
}

// ── Forecast Chart ─────────────────────────────────────────────────────────────
export function ForecastChart({ data }) {
  const lastActual = [...data].reverse().find((d) => !d.is_forecast)
  const splitMonth = lastActual?.month

  const chartData = data.map((d, i) => {
    const isFuture = Boolean(d.is_forecast)
    const isBridge = !isFuture && data[i + 1]?.is_forecast
    return {
      month: d.month,
      actual: isFuture ? null : d.actual,
      forecast: isFuture || isBridge ? d.forecast : null,
      range: isFuture || isBridge ? [Math.max(0, d.lower), d.upper] : null,
      lower: d.lower,
      upper: d.upper,
    }
  })

  const ticks = chartData
    .map((d) => d.month)
    .filter((_, i) => i % 4 === 0)

  return (
    <ResponsiveContainer width="100%" height={300}>
      <ComposedChart data={chartData} margin={{ top: 12, right: 12, bottom: 4, left: 4 }}>
        <defs>
          <linearGradient id="forecastBand" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stopColor="#34d399" stopOpacity={0.28} />
            <stop offset="100%" stopColor="#34d399" stopOpacity={0.04} />
          </linearGradient>
        </defs>
        <CartesianGrid strokeDasharray="3 3" stroke="#1e293b" vertical={false} />
        <XAxis
          dataKey="month"
          ticks={ticks}
          tick={{ fill: '#64748b', fontSize: 10 }}
          tickLine={false}
          axisLine={{ stroke: '#1e293b' }}
        />
        <YAxis
          domain={[0, 'auto']}
          tickFormatter={fmt}
          tick={{ fill: '#64748b', fontSize: 10 }}
          tickLine={false}
          axisLine={false}
          width={48}
        />
        <Tooltip content={<ForecastTooltip />} />
        <Legend
          wrapperStyle={{ fontSize: '11px', color: '#94a3b8', paddingTop: 8 }}
          iconType="plainline"
        />
        {splitMonth && (
          <ReferenceLine
            x={splitMonth}
            stroke="#475569"
            strokeDasharray="4 4"
            label={{ value: 'Forecast', fill: '#64748b', fontSize: 10, position: 'insideTopRight' }}
          />
        )}
        <Area
          type="monotone"
          dataKey="range"
          stroke="none"
          fill="url(#forecastBand)"
          name="80% confidence"
          legendType="square"
        />
        <Line
          type="monotone"
          dataKey="actual"
          stroke="#38bdf8"
          strokeWidth={2.5}
          dot={false}
          activeDot={{ r: 4, fill: '#38bdf8', stroke: '#0f172a', strokeWidth: 2 }}
          name="Actual revenue"
          connectNulls={false}
        />
        <Line
          type="monotone"
          dataKey="forecast"
          stroke="#34d399"
          strokeWidth={2}
          strokeDasharray="6 4"
          dot={false}
          activeDot={{ r: 4, fill: '#34d399', stroke: '#0f172a', strokeWidth: 2 }}
          name="6-month forecast"
          connectNulls={false}
        />
      </ComposedChart>
    </ResponsiveContainer>
  )
}

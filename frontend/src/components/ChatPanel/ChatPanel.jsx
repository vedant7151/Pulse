import { useState, useRef, useEffect } from 'react'
import {
  Bar, BarChart, CartesianGrid, Line, LineChart, ResponsiveContainer,
  Tooltip, XAxis, YAxis,
} from 'recharts'
import { streamQuery } from '../../api/client'
import { useChat } from '../../context/ChatContext'
import {
  AlertTriangle, ChevronDown, ChevronUp, Database, Globe, MessageSquare,
  Minus, Radio, RefreshCw, Send, Sparkles, Trash2, TrendingDown, TrendingUp,
} from 'lucide-react'

const SENTIMENT_CONFIG = {
  positive: { icon: TrendingUp,   label: 'Bullish / Positive', class: 'badge-positive' },
  negative: { icon: TrendingDown, label: 'Bearish / Negative', class: 'badge-negative' },
  neutral:  { icon: Minus,        label: 'Neutral',            class: 'badge-neutral'  },
}

const TOOL_BADGES = {
  get_live_snapshot:    { label: 'Live Feed',        icon: Radio,         cls: 'text-emerald-300 bg-emerald-950/60 border-emerald-800' },
  get_recent_anomalies: { label: 'Anomalies',        icon: AlertTriangle, cls: 'text-amber-300 bg-amber-950/60 border-amber-800' },
  get_forecast:         { label: 'Prophet Forecast', icon: TrendingUp,    cls: 'text-sky-300 bg-sky-950/60 border-sky-800' },
  get_exchange_spreads: { label: 'Exchange Spreads', icon: Globe,         cls: 'text-purple-300 bg-purple-950/60 border-purple-800' },
  run_analytics_sql:    { label: 'SQL Analytics',    icon: Database,      cls: 'text-blue-300 bg-blue-950/60 border-blue-800' },
}

const SUGGESTIONS = [
  "What is BTC-USD and ETH-USD trading at right now?",
  "What is the Prophet 14-day forecast for SOL-USD?",
  "Show the biggest recent Z-score anomalies",
  "Where are the largest Coinbase vs Kraken spreads?",
  "Compare total 30-day USD volume by sector",
  "Show BTC-USD daily closing price for the last 30 days",
]

function formatCell(value) {
  if (value == null) return '—'
  if (typeof value === 'number') {
    if (Math.abs(value) >= 1) {
      return Number.isInteger(value)
        ? value.toLocaleString()
        : value.toLocaleString(undefined, { maximumFractionDigits: 4 })
    }
    return value.toFixed(6)
  }
  return String(value)
}

function SentimentBadge({ sentiment }) {
  const cfg = SENTIMENT_CONFIG[sentiment] || SENTIMENT_CONFIG.neutral
  const Icon = cfg.icon
  return (
    <span className={cfg.class}>
      <Icon className="w-3 h-3" />
      {cfg.label}
    </span>
  )
}

function ToolBadge({ toolUsed, retried }) {
  const cfg = TOOL_BADGES[toolUsed]
  if (!cfg) return null
  const Icon = cfg.icon
  return (
    <div className="flex items-center gap-1.5 flex-wrap">
      <span className={`inline-flex items-center gap-1 text-[10px] font-medium px-2 py-0.5 rounded-full border ${cfg.cls}`}>
        <Icon className="w-2.5 h-2.5" />
        {cfg.label}
      </span>
      {retried && (
        <span className="inline-flex items-center gap-1 text-[10px] font-medium px-2 py-0.5 rounded-full border text-amber-300 bg-amber-950/50 border-amber-800">
          <RefreshCw className="w-2.5 h-2.5" />
          SQL auto-corrected
        </span>
      )}
    </div>
  )
}

function InlineChart({ chart }) {
  if (!chart?.data?.length || !chart?.series?.length) return null
  const tooltipStyle = {
    contentStyle: {
      backgroundColor: '#0f172a',
      border: '1px solid #334155',
      borderRadius: '8px',
      color: '#f1f5f9',
      fontSize: '11px',
    },
  }
  return (
    <div className="mt-3 rounded-lg border border-slate-700/80 bg-slate-900/70 p-3">
      {chart.title && <p className="text-[11px] font-medium text-slate-400 mb-2">{chart.title}</p>}
      <ResponsiveContainer width="100%" height={170}>
        {chart.type === 'line' ? (
          <LineChart data={chart.data} margin={{ top: 4, right: 8, bottom: 0, left: 0 }}>
            <CartesianGrid strokeDasharray="3 3" stroke="#1e293b" />
            <XAxis dataKey={chart.x_key} tick={{ fill: '#64748b', fontSize: 9 }} tickLine={false} minTickGap={24} />
            <YAxis domain={['auto', 'auto']} tick={{ fill: '#64748b', fontSize: 9 }} tickLine={false} axisLine={false} width={56} />
            <Tooltip {...tooltipStyle} />
            {chart.series.map((s) => (
              <Line
                key={s.key}
                type="monotone"
                dataKey={s.key}
                name={s.label}
                stroke={s.color || '#38bdf8'}
                strokeWidth={2}
                dot={false}
                connectNulls={false}
              />
            ))}
          </LineChart>
        ) : (
          <BarChart data={chart.data} margin={{ top: 4, right: 8, bottom: 0, left: 0 }}>
            <CartesianGrid strokeDasharray="3 3" stroke="#1e293b" vertical={false} />
            <XAxis dataKey={chart.x_key} tick={{ fill: '#64748b', fontSize: 9 }} tickLine={false} />
            <YAxis tick={{ fill: '#64748b', fontSize: 9 }} tickLine={false} axisLine={false} width={56} />
            <Tooltip {...tooltipStyle} />
            {chart.series.map((s) => (
              <Bar key={s.key} dataKey={s.key} name={s.label} fill={s.color || '#8b5cf6'} radius={[3, 3, 0, 0]} />
            ))}
          </BarChart>
        )}
      </ResponsiveContainer>
    </div>
  )
}

function ResultTable({ rows }) {
  if (!rows?.length) return null
  const cols = Object.keys(rows[0]).filter((c) => c !== 'mape_pct' && c !== 'confidence_interval').slice(0, 7)
  const shown = rows.slice(0, 8)
  return (
    <div className="mt-3 overflow-x-auto rounded-lg border border-slate-700">
      <table className="w-full text-xs">
        <thead>
          <tr className="bg-slate-950/60 text-slate-400">
            {cols.map((c) => (
              <th key={c} className="text-left font-medium px-3 py-1.5 whitespace-nowrap">{c}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          {shown.map((row, i) => (
            <tr key={i} className="border-t border-slate-800 text-slate-200">
              {cols.map((c) => (
                <td key={c} className="px-3 py-1.5 whitespace-nowrap tabular-nums">{formatCell(row[c])}</td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
      {rows.length > shown.length && (
        <p className="text-[11px] text-slate-500 px-3 py-1.5">Showing {shown.length} of {rows.length} rows</p>
      )}
    </div>
  )
}

function Message({ msg }) {
  const [sqlOpen, setSqlOpen] = useState(false)

  if (msg.role === 'user') {
    return (
      <div className="flex justify-end">
        <div className="bg-blue-600 text-white rounded-2xl rounded-tr-sm px-4 py-2.5 max-w-md text-sm">
          {msg.text}
        </div>
      </div>
    )
  }

  return (
    <div className="flex flex-col gap-2 max-w-full">
      <div className="bg-slate-800 rounded-2xl rounded-tl-sm px-4 py-3">
        {(msg.toolUsed || msg.retried) && (
          <div className="mb-2">
            <ToolBadge toolUsed={msg.toolUsed} retried={msg.retried} />
          </div>
        )}

        <div className="flex items-start gap-2 mb-1">
          <Sparkles className="w-3.5 h-3.5 text-blue-400 mt-0.5 flex-shrink-0" />
          <p className="text-sm text-slate-200 leading-relaxed whitespace-pre-wrap">
            {msg.text || <span className="inline-block w-2 h-4 bg-blue-400 animate-pulse rounded-sm" />}
          </p>
        </div>

        {msg.chart && <InlineChart chart={msg.chart} />}
        {msg.rows?.length > 0 && <ResultTable rows={msg.rows} />}

        {msg.rowCount === 0 && !msg.streaming && !msg.error && (
          <p className="text-xs text-amber-400/90 mt-2">
            No matching data rows were returned for that query.
          </p>
        )}

        {msg.sentiment && (
          <div className="mt-2.5 pt-2 border-t border-slate-700">
            <SentimentBadge sentiment={msg.sentiment} />
          </div>
        )}
      </div>

      {msg.sql && (
        <div className="bg-slate-900/70 border border-slate-800 rounded-xl overflow-hidden">
          <button
            onClick={() => setSqlOpen((o) => !o)}
            className="w-full flex items-center justify-between px-4 py-2 text-[11px] text-slate-500 hover:text-slate-300 transition-colors"
          >
            <span>Inspect generated SQL (read-only role)</span>
            {sqlOpen ? <ChevronUp className="w-3.5 h-3.5" /> : <ChevronDown className="w-3.5 h-3.5" />}
          </button>
          {sqlOpen && (
            <pre className="px-4 pb-3 text-xs text-slate-400 font-mono overflow-x-auto leading-relaxed whitespace-pre-wrap">
              {msg.sql}
            </pre>
          )}
        </div>
      )}

      {msg.error && (
        <p className="text-xs text-red-400 bg-red-900/20 border border-red-800 rounded-lg px-3 py-2">
          {msg.error}
        </p>
      )}
    </div>
  )
}

export default function ChatPanel() {
  const { messages, setMessages, setSessionId, sessionIdRef, clearChat } = useChat()
  const [input, setInput] = useState('')
  const [streaming, setStreaming] = useState(false)
  const bottomRef = useRef(null)

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: 'smooth' })
  }, [messages])

  const updateLast = (patch) =>
    setMessages((prev) => {
      if (!prev.length) return prev
      const copy = [...prev]
      const last = copy[copy.length - 1]
      const next = typeof patch === 'function' ? patch(last) : { ...last, ...patch }
      copy[copy.length - 1] = next
      return copy
    })

  const send = (question) => {
    const q = (question || input).trim()
    if (!q || streaming) return
    setInput('')
    setMessages((prev) => [
      ...prev,
      { id: Date.now(), role: 'user', text: q },
      {
        id: Date.now() + 1,
        role: 'assistant',
        text: '',
        sql: null,
        toolUsed: null,
        retried: false,
        chart: null,
        rows: null,
        sentiment: null,
        streaming: true,
      },
    ])
    setStreaming(true)

    streamQuery(
      q,
      sessionIdRef.current,
      (token) => updateLast((prev) => ({ ...prev, text: (prev.text || '') + token })),
      (meta) => {
        if (meta.session_id) {
          setSessionId(meta.session_id)
          sessionIdRef.current = meta.session_id
        }
        updateLast({
          sql: meta.sql,
          toolUsed: meta.tool_used,
          retried: Boolean(meta.retried),
          chart: meta.chart || null,
          rowCount: meta.row_count,
          rows: meta.rows || [],
        })
      },
      (donePayload) => {
        setStreaming(false)
        updateLast((prev) => ({
          ...prev,
          streaming: false,
          sentiment: donePayload?.sentiment || 'neutral',
          toolUsed: donePayload?.tool_used || prev.toolUsed,
          retried: Boolean(donePayload?.retried ?? prev.retried),
        }))
      },
      (err) => {
        updateLast({ error: typeof err === 'string' ? err : 'Stream error', streaming: false })
        setStreaming(false)
      }
    )
  }

  const handleKey = (e) => {
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault()
      send()
    }
  }

  return (
    <div className="flex flex-col h-[calc(100vh-14rem)] max-h-[820px]">
      <div className="flex items-center gap-2 mb-4 flex-wrap">
        <MessageSquare className="w-5 h-5 text-blue-400" />
        <h2 className="font-semibold text-white">Ask the Data</h2>
        <span className="text-[11px] bg-blue-900/50 text-blue-300 border border-blue-800 px-2 py-0.5 rounded-full">
          Tool-Calling · Charts · Streaming
        </span>
        {messages.length > 0 && (
          <button
            onClick={clearChat}
            className="ml-auto text-xs text-slate-500 hover:text-slate-200 flex items-center gap-1"
            title="Clear chat history"
          >
            <Trash2 className="w-3.5 h-3.5" />
            New chat
          </button>
        )}
      </div>

      <div className="flex-1 overflow-y-auto space-y-4 pr-1 mb-4 scrollbar-thin">
        {messages.length === 0 && (
          <div className="flex flex-col items-center justify-center h-full gap-4">
            <p className="text-slate-400 text-sm text-center max-w-lg">
              Ask anything about live prices, Coinbase vs. Kraken spreads, Z-score anomalies,
              Prophet forecasts, or 30-day sector trends — Pulse picks the right tool automatically and renders inline charts.
            </p>
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-2 w-full max-w-2xl">
              {SUGGESTIONS.map((s) => (
                <button
                  key={s}
                  onClick={() => send(s)}
                  className="text-left text-xs text-slate-300 bg-slate-800/60 hover:bg-slate-800 border border-slate-700 rounded-lg px-3 py-2.5 transition-colors"
                >
                  {s}
                </button>
              ))}
            </div>
          </div>
        )}
        {messages.map((msg) => (
          <Message key={msg.id} msg={msg} />
        ))}
        <div ref={bottomRef} />
      </div>

      <div className="flex gap-2">
        <textarea
          className="input-field flex-1 resize-none h-11 pt-2.5 text-sm"
          placeholder="e.g. Compare 30-day USD volume across sectors or forecast SOL-USD"
          value={input}
          onChange={(e) => setInput(e.target.value)}
          onKeyDown={handleKey}
          disabled={streaming}
          rows={1}
        />
        <button
          onClick={() => send()}
          disabled={!input.trim() || streaming}
          className="btn-primary px-3 flex items-center"
          title="Send (Enter)"
        >
          {streaming
            ? <div className="w-4 h-4 border-2 border-white border-t-transparent rounded-full animate-spin" />
            : <Send className="w-4 h-4" />
          }
        </button>
      </div>
      <p className="text-xs text-slate-600 mt-1.5">Press Enter to send · Shift+Enter for new line</p>
    </div>
  )
}

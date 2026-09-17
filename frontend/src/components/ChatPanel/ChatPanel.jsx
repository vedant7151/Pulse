import { useState, useRef, useEffect } from 'react'
import { streamQuery } from '../../api/client'
import { useChat } from '../../context/ChatContext'
import { Send, ChevronDown, ChevronUp, MessageSquare, Sparkles, TrendingUp, TrendingDown, Minus, Trash2 } from 'lucide-react'

const SENTIMENT_CONFIG = {
  positive: { icon: TrendingUp,   label: 'Positive', class: 'badge-positive' },
  negative: { icon: TrendingDown, label: 'Negative', class: 'badge-negative' },
  neutral:  { icon: Minus,        label: 'Neutral',  class: 'badge-neutral'  },
}

const SUGGESTIONS = [
  'Which region had the highest sales last year?',
  'What are the top 5 sub-categories by revenue?',
  'Show monthly sales trend for Technology category',
  'Which customer segment orders most frequently?',
  'Compare revenue in Q1 vs Q4 across all years',
]

function formatCell(value) {
  if (value == null) return '—'
  if (typeof value === 'number') {
    return Number.isInteger(value)
      ? value.toLocaleString()
      : value.toLocaleString(undefined, { maximumFractionDigits: 2 })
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

function ResultTable({ rows }) {
  if (!rows?.length) return null
  const cols = Object.keys(rows[0])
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
                <td key={c} className="px-3 py-1.5 whitespace-nowrap">{formatCell(row[c])}</td>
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
        <div className="bg-blue-600 text-white rounded-2xl rounded-tr-sm px-4 py-2.5 max-w-sm text-sm">
          {msg.text}
        </div>
      </div>
    )
  }

  return (
    <div className="flex flex-col gap-2 max-w-full">
      <div className="bg-slate-800 rounded-2xl rounded-tl-sm px-4 py-3">
        <div className="flex items-start gap-2 mb-1">
          <Sparkles className="w-3.5 h-3.5 text-blue-400 mt-0.5 flex-shrink-0" />
          <p className="text-sm text-slate-200 leading-relaxed whitespace-pre-wrap">
            {msg.text || <span className="inline-block w-2 h-4 bg-blue-400 animate-pulse rounded-sm" />}
          </p>
        </div>

        {msg.rows?.length > 0 && <ResultTable rows={msg.rows} />}

        {msg.rowCount === 0 && !msg.streaming && (
          <p className="text-xs text-amber-400/90 mt-2">
            No matching rows in the Superstore data (2015–2018). Try asking about that period.
          </p>
        )}

        {msg.sentiment && (
          <div className="mt-2 pt-2 border-t border-slate-700">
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
            <span>Optional: how this was looked up</span>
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
      { id: Date.now() + 1, role: 'assistant', text: '', sql: null, rows: null, sentiment: null, streaming: true },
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
          rowCount: meta.row_count,
          rows: meta.rows || [],
        })
      },
      () => {
        setStreaming(false)
        updateLast((prev) => {
          const text = (prev.text || '').toLowerCase()
          let sentiment = 'neutral'
          if (text.includes('increased') || text.includes('growth') || text.includes('highest') || text.includes('strong')) {
            sentiment = 'positive'
          } else if (text.includes('decreased') || text.includes('declined') || text.includes('lowest') || text.includes('drop')) {
            sentiment = 'negative'
          }
          return { ...prev, streaming: false, sentiment }
        })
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
    <div className="flex flex-col h-[calc(100vh-12rem)] max-h-[780px]">
      <div className="flex items-center gap-2 mb-4">
        <MessageSquare className="w-5 h-5 text-blue-400" />
        <h2 className="font-semibold text-white">Ask the Data</h2>
        <span className="text-xs bg-blue-900/50 text-blue-400 border border-blue-800 px-2 py-0.5 rounded-full">AI · Streaming</span>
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
            <p className="text-slate-500 text-sm text-center max-w-md">
              Ask a question in plain English. You&apos;ll get the answer and a small results table — you don&apos;t need to read or run any SQL.
            </p>
            <div className="flex flex-col gap-2 w-full max-w-md">
              {SUGGESTIONS.map((s) => (
                <button
                  key={s}
                  onClick={() => send(s)}
                  className="text-left text-xs text-slate-400 bg-slate-800/60 hover:bg-slate-800 border border-slate-700 rounded-lg px-3 py-2 transition-colors"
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
          placeholder="e.g. Which product had the highest sales in the West region?"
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

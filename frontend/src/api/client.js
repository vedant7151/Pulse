import axios from 'axios'

export const BASE_URL = import.meta.env.VITE_API_URL || 'http://localhost:8000'
export const WS_URL = BASE_URL.startsWith('http')
  ? BASE_URL.replace(/^http/, 'ws')
  : `${window.location.origin.replace(/^http/, 'ws')}${BASE_URL.startsWith('/') ? '' : '/'}${BASE_URL}`
export const IS_SAME_ORIGIN_API = !BASE_URL.startsWith('http')

const api = axios.create({ baseURL: BASE_URL })

// Attach JWT token to every request
api.interceptors.request.use((config) => {
  const token = localStorage.getItem('auth_token')
  if (token) config.headers.Authorization = `Bearer ${token}`
  return config
})

// Clear session cleanly on 401 (no broken /login redirect without a router)
api.interceptors.response.use(
  (res) => res,
  (err) => {
    if (err.response?.status === 401) {
      localStorage.removeItem('auth_token')
      localStorage.removeItem('auth_role')
      localStorage.removeItem('auth_user')
      window.dispatchEvent(new Event('pulse:unauthorized'))
    }
    return Promise.reject(err)
  }
)

// ── Auth ──────────────────────────────────────────────────────────────────────
export const login = async (username, password) => {
  const params = new URLSearchParams({ username, password })
  const res = await axios.post(`${BASE_URL}/auth/token`, params, {
    headers: { 'Content-Type': 'application/x-www-form-urlencoded' },
  })
  return res.data
}

// ── Market Analytics ──────────────────────────────────────────────────────────
export const fetchAssets = () => api.get('/market/assets').then((r) => r.data)
export const fetchLiveMarket = () => api.get('/market/live').then((r) => r.data)
export const fetchCandles = (symbol = 'BTC-USD', timeframe = '1h', exchange = 'coinbase', limit = 160) =>
  api
    .get('/market/candles', { params: { symbol, timeframe, exchange, limit } })
    .then((r) => r.data)
export const fetchSpreads = () => api.get('/market/spreads').then((r) => r.data)
export const fetchSectors = () => api.get('/market/sectors').then((r) => r.data)
export const fetchMovers = (limit = 8) =>
  api.get('/market/movers', { params: { limit } }).then((r) => r.data)
export const fetchScatter = (days = 30) =>
  api.get('/market/scatter', { params: { days } }).then((r) => r.data)
export const fetchCorrelations = (days = 30) =>
  api.get('/market/correlations', { params: { days } }).then((r) => r.data)
export const fetchAnomalies = (params = {}) =>
  api.get('/market/anomalies', { params }).then((r) => r.data)
export const fetchStreamHealth = () => api.get('/market/health').then((r) => r.data)

// ── Forecasting (Prophet) ─────────────────────────────────────────────────────
export const fetchAvailableForecasts = () =>
  api.get('/forecast/summary/available').then((r) => r.data)
export const fetchForecast = (symbol = 'BTC-USD', timeframe = '1d') =>
  api.get(`/forecast/${encodeURIComponent(symbol)}`, { params: { timeframe } }).then((r) => r.data)
export const triggerForecast = (symbol, timeframe = '1d', periods = 14) =>
  api
    .post(`/forecast/${encodeURIComponent(symbol)}/run`, null, { params: { timeframe, periods } })
    .then((r) => r.data)

// ── AI Summary & Chat ─────────────────────────────────────────────────────────
export const fetchMarketSummary = () => api.get('/summary/market').then((r) => r.data)

export const fetchChatHistory = () => api.get('/chat/history').then((r) => r.data)
export const syncChatHistory = (messages, sessionId) =>
  api.post('/chat/history', { messages, session_id: sessionId }).then((r) => r.data)

export const streamQuery = (question, sessionId, onToken, onMeta, onDone, onError) => {
  const token = localStorage.getItem('auth_token')
  fetch(`${BASE_URL}/query/stream`, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      Authorization: `Bearer ${token}`,
    },
    body: JSON.stringify({ question, session_id: sessionId }),
  })
    .then(async (res) => {
      if (!res.ok) throw new Error(`HTTP ${res.status}`)
      const reader = res.body.getReader()
      const decoder = new TextDecoder()
      let buffer = ''

      while (true) {
        const { done, value } = await reader.read()
        if (done) break
        buffer += decoder.decode(value, { stream: true })
        const lines = buffer.split('\n')
        buffer = lines.pop()

        for (const line of lines) {
          if (!line.startsWith('data: ')) continue
          try {
            const payload = JSON.parse(line.slice(6))
            if (payload.type === 'meta') onMeta(payload)
            else if (payload.type === 'token') onToken(payload.text)
            else if (payload.type === 'done') onDone(payload)
            else if (payload.type === 'error') onError(payload.error)
            else if (payload.error) onError(payload.error)
          } catch {}
        }
      }
    })
    .catch(onError)
}

// ── Export ────────────────────────────────────────────────────────────────────
export const downloadPDF = async () => {
  const token = localStorage.getItem('auth_token')
  const res = await fetch(`${BASE_URL}/export/pdf`, {
    headers: { Authorization: `Bearer ${token}` },
  })
  if (!res.ok) throw new Error('PDF export failed')
  const blob = await res.blob()
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = 'pulse_crypto_report.pdf'
  a.click()
  URL.revokeObjectURL(url)
}

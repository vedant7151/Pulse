import axios from 'axios'

const BASE_URL = 'http://localhost:8000'

const api = axios.create({ baseURL: BASE_URL })

// Attach JWT token to every request
api.interceptors.request.use((config) => {
  const token = localStorage.getItem('auth_token')
  if (token) config.headers.Authorization = `Bearer ${token}`
  return config
})

// Redirect to login on 401
api.interceptors.response.use(
  (res) => res,
  (err) => {
    if (err.response?.status === 401) {
      localStorage.removeItem('auth_token')
      localStorage.removeItem('auth_role')
      window.location.href = '/login'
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

// ── Metrics ───────────────────────────────────────────────────────────────────
export const fetchMonthlyRevenue  = () => api.get('/metrics/monthly-revenue').then(r => r.data)
export const fetchRegionBreakdown = () => api.get('/metrics/region-breakdown').then(r => r.data)
export const fetchTopProducts     = () => api.get('/metrics/top-products').then(r => r.data)
export const fetchMomGrowth       = () => api.get('/metrics/mom-growth').then(r => r.data)
export const fetchCategoryBreakdown = () => api.get('/metrics/category-breakdown').then(r => r.data)
export const fetchSegmentBreakdown  = () => api.get('/metrics/segment-breakdown').then(r => r.data)

// ── AI ────────────────────────────────────────────────────────────────────────
export const fetchWeeklySummary = () => api.get('/summary/weekly').then(r => r.data)

export const postQuery = (question, sessionId) =>
  api.post('/query', { question, session_id: sessionId }).then(r => r.data)

export const fetchChatHistory = () =>
  api.get('/chat/history').then(r => r.data)

export const syncChatHistory = (messages, sessionId) =>
  api.post('/chat/history', { messages, session_id: sessionId }).then(r => r.data)

// Streaming query — returns an EventSource-like reader
export const streamQuery = (question, sessionId, onToken, onMeta, onDone, onError) => {
  const token = localStorage.getItem('auth_token')
  const url = `${BASE_URL}/query/stream`

  fetch(url, {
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
        buffer = lines.pop() // keep incomplete line

        for (const line of lines) {
          if (!line.startsWith('data: ')) continue
          try {
            const payload = JSON.parse(line.slice(6))
            if (payload.type === 'meta') onMeta(payload)
            else if (payload.type === 'token') onToken(payload.text)
            else if (payload.type === 'done') onDone()
            else if (payload.type === 'error') onError(payload.error)
            else if (payload.error) onError(payload.error)
          } catch {}
        }
      }
    })
    .catch(onError)
}

// ── Forecasting ───────────────────────────────────────────────────────────────
export const fetchForecast  = (periods = 6) =>
  api.get(`/forecast/revenue?periods=${periods}`).then(r => r.data)
export const fetchAnomalies = (zThreshold = 2.0) =>
  api.get(`/forecast/anomalies?z_threshold=${zThreshold}`).then(r => r.data)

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
  a.download = 'superstore_report.pdf'
  a.click()
  URL.revokeObjectURL(url)
}

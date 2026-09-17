import { createContext, useCallback, useContext, useEffect, useRef, useState } from 'react'
import { fetchChatHistory, syncChatHistory } from '../api/client'
import { useAuth } from './AuthContext'

const ChatContext = createContext(null)

function storageKey(user) {
  return `si_chat_${user || 'anon'}`
}

function loadLocal(user) {
  try {
    const raw = localStorage.getItem(storageKey(user))
    if (!raw) return { messages: [], sessionId: null }
    const parsed = JSON.parse(raw)
    const messages = Array.isArray(parsed.messages)
      ? parsed.messages.map((m) => ({ ...m, streaming: false }))
      : []
    return { messages, sessionId: parsed.sessionId || null }
  } catch {
    return { messages: [], sessionId: null }
  }
}

function toStore(messages) {
  return messages
    .filter((m) => m.role === 'user' || (m.text && String(m.text).trim()) || m.error)
    .map((m) => ({ ...m, streaming: false }))
}

export function ChatProvider({ children }) {
  const { user, isAuthenticated } = useAuth()
  if (!isAuthenticated) return children
  return (
    <ChatStore key={user} user={user}>
      {children}
    </ChatStore>
  )
}

function ChatStore({ user, children }) {
  const initial = loadLocal(user)
  const [messages, setMessages] = useState(initial.messages)
  const [sessionId, setSessionId] = useState(initial.sessionId)
  const [hydrated, setHydrated] = useState(initial.messages.length > 0)
  const sessionIdRef = useRef(initial.sessionId)
  const persistTimer = useRef(null)

  const persist = useCallback((msgs, sid) => {
    const stored = toStore(msgs)
    localStorage.setItem(storageKey(user), JSON.stringify({ messages: stored, sessionId: sid }))
    syncChatHistory(stored, sid).catch(() => {})
  }, [user])

  useEffect(() => {
    sessionIdRef.current = sessionId
  }, [sessionId])

  useEffect(() => {
    if (initial.messages.length) return undefined
    let cancelled = false
    fetchChatHistory()
      .then((data) => {
        if (cancelled || !data?.messages?.length) return
        setMessages(data.messages)
        if (data.session_id) {
          setSessionId(data.session_id)
          sessionIdRef.current = data.session_id
        }
      })
      .catch(() => {})
      .finally(() => {
        if (!cancelled) setHydrated(true)
      })
    return () => { cancelled = true }
  }, [user]) // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    if (!hydrated) return
    clearTimeout(persistTimer.current)
    persistTimer.current = setTimeout(() => persist(messages, sessionId), 250)
    return () => clearTimeout(persistTimer.current)
  }, [messages, sessionId, hydrated, persist])

  const clearChat = () => {
    setMessages([])
    setSessionId(null)
    sessionIdRef.current = null
    localStorage.removeItem(storageKey(user))
    syncChatHistory([], null).catch(() => {})
  }

  return (
    <ChatContext.Provider
      value={{ messages, setMessages, sessionId, setSessionId, sessionIdRef, clearChat }}
    >
      {children}
    </ChatContext.Provider>
  )
}

export const useChat = () => {
  const ctx = useContext(ChatContext)
  if (!ctx) throw new Error('useChat must be used inside ChatProvider')
  return ctx
}

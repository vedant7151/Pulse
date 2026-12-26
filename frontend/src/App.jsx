import { useState } from 'react'
import { AuthProvider, useAuth } from './context/AuthContext'
import { ChatProvider } from './context/ChatContext'
import LoginPage from './components/Auth/LoginPage'
import Dashboard from './components/Dashboard/Dashboard'
import WeeklySummary from './components/Summary/WeeklySummary'
import ChatPanel from './components/ChatPanel/ChatPanel'
import {
  Activity, MessageSquare, LayoutDashboard, LogOut, User, Menu, X,
} from 'lucide-react'

const NAV = [
  { id: 'dashboard', label: 'Market Dashboard', Icon: LayoutDashboard },
  { id: 'chat',      label: 'Ask the Data',     Icon: MessageSquare },
]

function Layout() {
  const { user, role, logout } = useAuth()
  const [active, setActive]     = useState('dashboard')
  const [menuOpen, setMenuOpen] = useState(false)
  const nav = role === 'admin' ? NAV : NAV.filter((n) => n.id !== 'chat')

  return (
    <div className="min-h-screen flex flex-col bg-slate-950">
      {/* Top nav */}
      <header className="bg-slate-900/95 backdrop-blur border-b border-slate-800 sticky top-0 z-40">
        <div className="max-w-[1440px] mx-auto px-4 h-14 flex items-center justify-between">
          {/* Logo */}
          <div className="flex items-center gap-3">
            <div className="p-1.5 bg-blue-600 rounded-lg">
              <Activity className="w-5 h-5 text-white" />
            </div>
            <div className="hidden sm:flex items-baseline gap-2">
              <span className="font-bold text-white tracking-tight">Pulse</span>
              <span className="text-xs text-slate-400">Crypto Market Intelligence</span>
            </div>
          </div>

          {/* Desktop nav */}
          <nav className="hidden sm:flex items-center gap-1">
            {nav.map(({ id, label, Icon }) => (
              <button
                key={id}
                onClick={() => setActive(id)}
                className={`flex items-center gap-2 px-3 py-1.5 rounded-lg text-sm font-medium transition-colors ${
                  active === id
                    ? 'bg-blue-600 text-white'
                    : 'text-slate-400 hover:text-slate-200 hover:bg-slate-800'
                }`}
              >
                <Icon className="w-4 h-4" />
                {label}
              </button>
            ))}
          </nav>

          {/* Right: user info + logout */}
          <div className="flex items-center gap-3">
            <div className="hidden sm:flex items-center gap-2 text-sm">
              <div className="p-1 bg-slate-800 rounded-full">
                <User className="w-3.5 h-3.5 text-slate-400" />
              </div>
              <span className="text-slate-300">{user}</span>
              <span className={`text-xs px-2 py-0.5 rounded-full ${
                role === 'admin'
                  ? 'bg-blue-900/50 text-blue-400 border border-blue-800'
                  : 'bg-slate-800 text-slate-400 border border-slate-700'
              }`}>{role}</span>
            </div>
            <button onClick={logout} className="text-slate-500 hover:text-slate-200 transition-colors" title="Logout">
              <LogOut className="w-4 h-4" />
            </button>
            <button onClick={() => setMenuOpen((o) => !o)} className="sm:hidden text-slate-400 hover:text-white">
              {menuOpen ? <X className="w-5 h-5" /> : <Menu className="w-5 h-5" />}
            </button>
          </div>
        </div>

        {/* Mobile nav */}
        {menuOpen && (
          <div className="sm:hidden border-t border-slate-800 px-4 py-3 space-y-1">
            {nav.map(({ id, label, Icon }) => (
              <button
                key={id}
                onClick={() => { setActive(id); setMenuOpen(false) }}
                className={`w-full flex items-center gap-2 px-3 py-2 rounded-lg text-sm ${
                  active === id ? 'bg-blue-600 text-white' : 'text-slate-400 hover:bg-slate-800'
                }`}
              >
                <Icon className="w-4 h-4" />
                {label}
              </button>
            ))}
          </div>
        )}
      </header>

      {/* Main content */}
      <main className="flex-1 max-w-[1440px] mx-auto w-full px-4 py-5">
        <div className="mb-5">
          <WeeklySummary />
        </div>

        <div className={active === 'dashboard' ? 'block' : 'hidden'}>
          <Dashboard />
        </div>
        <div className={active === 'chat' ? 'block' : 'hidden'}>
          <ChatPanel />
        </div>
      </main>
    </div>
  )
}

function AppInner() {
  const { isAuthenticated } = useAuth()
  return isAuthenticated ? <Layout /> : <LoginPage />
}

export default function App() {
  return (
    <AuthProvider>
      <ChatProvider>
        <AppInner />
      </ChatProvider>
    </AuthProvider>
  )
}

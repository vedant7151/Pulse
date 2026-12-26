import { createContext, useContext, useState, useCallback, useEffect } from 'react'
import { login as apiLogin } from '../api/client'

const AuthContext = createContext(null)

export function AuthProvider({ children }) {
  const [token, setToken] = useState(() => localStorage.getItem('auth_token'))
  const [role, setRole]   = useState(() => localStorage.getItem('auth_role'))
  const [user, setUser]   = useState(() => localStorage.getItem('auth_user'))

  const login = useCallback(async (username, password) => {
    const data = await apiLogin(username, password)
    localStorage.setItem('auth_token', data.access_token)
    localStorage.setItem('auth_role', data.role)
    localStorage.setItem('auth_user', username)
    setToken(data.access_token)
    setRole(data.role)
    setUser(username)
  }, [])

  const logout = useCallback(() => {
    localStorage.removeItem('auth_token')
    localStorage.removeItem('auth_role')
    localStorage.removeItem('auth_user')
    setToken(null)
    setRole(null)
    setUser(null)
  }, [])

  useEffect(() => {
    const onUnauthorized = () => logout()
    window.addEventListener('pulse:unauthorized', onUnauthorized)
    return () => window.removeEventListener('pulse:unauthorized', onUnauthorized)
  }, [logout])

  return (
    <AuthContext.Provider value={{ token, role, user, login, logout, isAuthenticated: !!token }}>
      {children}
    </AuthContext.Provider>
  )
}

export const useAuth = () => useContext(AuthContext)

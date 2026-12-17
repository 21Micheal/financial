/**
 * AuthBootstrap — Financial System
 *
 * Waits for Zustand persist rehydration BEFORE evaluating auth state.
 * Without this, every tab open / page refresh sees null tokens for one render
 * cycle and RequireAuth redirects to /login before localStorage is applied.
 */
import { useEffect, useState } from 'react'
import { useAuthStore } from '../store/authStore'
import { authAPI } from '../services/api'

export function AuthBootstrap({ children }: { children: React.ReactNode }) {
  // hasHydrated() is synchronously true if the store already loaded (e.g. re-render);
  // false on the very first render of a new tab before localStorage is read.
  const [hydrated, setHydrated] = useState(() => useAuthStore.persist.hasHydrated())

  const accessToken = useAuthStore((s) => s.accessToken)
  const user        = useAuthStore((s) => s.user)
  const setUser     = useAuthStore((s) => s.setUser)
  const logout      = useAuthStore((s) => s.logout)
  const [ready, setReady] = useState(false)

  // Step 1: wait for Zustand to read localStorage
  useEffect(() => {
    if (hydrated) return
    const unsub = useAuthStore.persist.onFinishHydration(() => setHydrated(true))
    return unsub
  }, [hydrated])

  // Step 2: once hydrated, validate the stored token
  useEffect(() => {
    if (!hydrated) return

    if (!accessToken) { setReady(true); return }
    if (user)         { setReady(true); return }

    let cancelled = false
    authAPI.me(accessToken)
      .then(({ data }) => { if (!cancelled) setUser(data) })
      .catch(()        => { if (!cancelled) logout() })
      .finally(()      => { if (!cancelled) setReady(true) })

    return () => { cancelled = true }
  }, [hydrated, accessToken, user, setUser, logout])

  if (!hydrated || !ready) {
    // Match SSO transition chrome — avoid a dark flash before the login page.
    return (
      <div
        style={{
          minHeight: '100vh',
          display: 'flex',
          flexDirection: 'column',
          alignItems: 'center',
          justifyContent: 'center',
          background:
            'radial-gradient(900px 480px at 100% 0%, rgba(26,132,199,0.22), transparent 55%), linear-gradient(160deg, #f4f8fc 0%, #e8f1f8 100%)',
          color: '#33415c',
          fontSize: '0.875rem',
          fontWeight: 500,
        }}
      >
        <div className="auth-blue-lines" aria-hidden="true">
          <span /><span /><span /><span />
        </div>
        <p style={{ marginTop: '2rem' }}>Loading…</p>
      </div>
    )
  }

  return <>{children}</>
}

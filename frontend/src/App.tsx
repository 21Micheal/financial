import { BrowserRouter, Routes, Route, Navigate, useLocation } from 'react-router-dom'
import { useAuthStore } from './store/authStore'
import LoginPage from './pages/LoginPage'
import LauncherPage from './pages/LauncherPage'
import OIDCCallbackPage from './pages/OIDCCallbackPage'
import BreakGlassRedeemPage from './pages/BreakGlassRedeemPage'
import ChangePasswordPage from './pages/ChangePasswordPage'
import UsersPage from './pages/UsersPage'
import GeneralLedgerPage from './pages/GeneralLedgerPage'
import BusinessUnitAdminPage from './pages/BusinessUnitAdminPage'
import BusinessUnitSetupPage from './pages/BusinessUnitSetupPage'
import ReportingPage from './pages/ReportingPage'
import { AuthBootstrap } from './components/AuthBootstrap'
import { AuthTransitionHost } from './components/AuthTransitionScreen'
import { useEffect } from 'react'
import type { ReactNode } from 'react'

/** fix #10F: gate every protected route — redirects to /login when unauthenticated */
function RequireAuth({ children }: { children: ReactNode }) {
  const isAuthenticated = useAuthStore((s) => s.isAuthenticated)
  const user = useAuthStore((s) => s.user)
  const location = useLocation()

  if (!isAuthenticated) {
    return <Navigate to="/login" state={{ from: location.pathname }} replace />
  }

  /** fix #7D: force password change before accessing any other page */
  if (user?.must_change_password && location.pathname !== '/change-password') {
    return <Navigate to="/change-password" replace />
  }

  return <>{children}</>
}

/** Redirect authenticated users away from login page */
function LoginRedirect() {
  const isAuthenticated = useAuthStore((s) => s.isAuthenticated)
  const location = useLocation()

  useEffect(() => {
    if (isAuthenticated && location.pathname === '/login') {
      window.location.href = '/launcher'
    }
  }, [isAuthenticated, location.pathname])

  return null
}

function App() {
  return (
    <BrowserRouter>
      <AuthBootstrap>
        <AuthTransitionHost />
        <LoginRedirect />
        <Routes>
          {/* Public */}
          <Route path="/login"         element={<LoginPage />} />
          <Route path="/auth/callback" element={<OIDCCallbackPage />} />
          <Route path="/auth/break-glass" element={<BreakGlassRedeemPage />} />

          {/* Protected */}
          <Route path="/change-password" element={<RequireAuth><ChangePasswordPage /></RequireAuth>} />
          <Route path="/launcher"        element={<RequireAuth><LauncherPage /></RequireAuth>} />
          <Route path="/gl"                        element={<RequireAuth><GeneralLedgerPage /></RequireAuth>} />
          <Route path="/gl/setup/ledger-books"     element={<RequireAuth><GeneralLedgerPage /></RequireAuth>} />
          <Route path="/gl/setup/budget-labels"    element={<RequireAuth><GeneralLedgerPage /></RequireAuth>} />
          <Route path="/gl/setup/ledger-setup"     element={<RequireAuth><GeneralLedgerPage /></RequireAuth>} />
          <Route path="/gl/accounts"               element={<RequireAuth><GeneralLedgerPage /></RequireAuth>} />
          <Route path="/gl/journals"               element={<RequireAuth><GeneralLedgerPage /></RequireAuth>} />
          <Route path="/reporting"                 element={<RequireAuth><ReportingPage /></RequireAuth>} />
          <Route path="/reporting/setup/report-models" element={<RequireAuth><ReportingPage /></RequireAuth>} />
          <Route path="/bua"                    element={<RequireAuth><BusinessUnitAdminPage /></RequireAuth>} />
          <Route path="/bua/units/:buId/setup" element={<RequireAuth><BusinessUnitSetupPage /></RequireAuth>} />
          <Route path="/users"           element={<RequireAuth><UsersPage /></RequireAuth>} />

          {/* Default */}
          <Route path="/" element={<Navigate to="/launcher" replace />} />
        </Routes>
      </AuthBootstrap>
    </BrowserRouter>
  )
}

export default App

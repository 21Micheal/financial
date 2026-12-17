import { useEffect, useState } from "react";
import {
  clearAuthTransition,
  getAuthTransition,
  subscribeAuthTransition,
  type AuthTransitionMode,
} from "../lib/authTransition";

/**
 * Calm full-page wait state (Infor-style blue lines) for SSO callback / sign-out.
 */
export function AuthTransitionScreen({
  mode: forcedMode,
  error,
  onErrorDismiss,
}: {
  mode?: AuthTransitionMode;
  error?: string | null;
  onErrorDismiss?: () => void;
}) {
  const [mode, setMode] = useState<AuthTransitionMode>(
    () => forcedMode ?? getAuthTransition()
  );

  useEffect(() => {
    if (forcedMode !== undefined) {
      setMode(forcedMode);
      return;
    }
    return subscribeAuthTransition(() => setMode(getAuthTransition()));
  }, [forcedMode]);

  if (!mode && !error) return null;

  const label =
    error
      ? null
      : mode === "signout"
        ? "Signing out…"
        : "Signing you in…";

  return (
    <div
      className="fixed inset-0 z-[9999] flex flex-col items-center justify-center px-6"
      style={{
        background:
          "radial-gradient(900px 480px at 100% 0%, rgba(26,132,199,0.22), transparent 55%), radial-gradient(700px 400px at 0% 100%, rgba(26,132,199,0.10), transparent 55%), linear-gradient(160deg, #f4f8fc 0%, #e8f1f8 100%)",
      }}
      role="status"
      aria-live="polite"
      aria-busy={!error}
    >
      {!error && (
        <>
          <div className="auth-blue-lines" aria-hidden="true">
            <span />
            <span />
            <span />
            <span />
          </div>
          <p className="mt-8 text-sm font-medium tracking-wide text-[#33415c]">
            {label}
          </p>
        </>
      )}

      {error && (
        <div className="w-full max-w-md rounded-lg border border-[#f7c3c9] bg-white p-6 shadow-sm">
          <p className="text-sm text-[#a8101e]">{error}</p>
          <button
            type="button"
            className="mt-4 w-full bg-[#287EAD] py-2.5 text-sm font-semibold text-white transition hover:bg-[#1f6a92]"
            onClick={() => {
              clearAuthTransition();
              onErrorDismiss?.();
            }}
          >
            Back to sign in
          </button>
        </div>
      )}
    </div>
  );
}

/** App-root listener so sign-out can cover the UI before auth state clears. */
export function AuthTransitionHost() {
  const [mode, setMode] = useState<AuthTransitionMode>(() => getAuthTransition());

  useEffect(() => subscribeAuthTransition(() => setMode(getAuthTransition())), []);

  if (!mode) return null;
  return <AuthTransitionScreen mode={mode} />;
}

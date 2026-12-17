/**
 * Full-viewport transition overlay for SSO sign-in / sign-out so users never
 * see technical handshake copy or a flash of /login mid-logout.
 */
export type AuthTransitionMode = "signin" | "signout" | null;

const STORAGE_KEY = "hub_auth_transition";
const listeners = new Set<() => void>();

let mode: AuthTransitionMode =
  (typeof sessionStorage !== "undefined"
    ? (sessionStorage.getItem(STORAGE_KEY) as AuthTransitionMode)
    : null) || null;

export function getAuthTransition(): AuthTransitionMode {
  return mode;
}

export function setAuthTransition(next: AuthTransitionMode): void {
  mode = next;
  try {
    if (next) sessionStorage.setItem(STORAGE_KEY, next);
    else sessionStorage.removeItem(STORAGE_KEY);
  } catch {
    /* ignore */
  }
  listeners.forEach((fn) => fn());
}

export function clearAuthTransition(): void {
  setAuthTransition(null);
}

export function subscribeAuthTransition(fn: () => void): () => void {
  listeners.add(fn);
  return () => listeners.delete(fn);
}

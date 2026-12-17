import { useCallback } from "react";
import { useAuthStore } from "../store/authStore";
import { oidcLogout } from "./oidcClient";
import { authAPI } from "../services/api";
import { setAuthTransition } from "./authTransition";

/**
 * Signs the user out of the local hub session and redirects through Keycloak SLO.
 * Shows a full-page transition first so clearing auth does not flash /login.
 */
export function useSignOut() {
  return useCallback(async () => {
    // Cover the UI before logout() clears isAuthenticated (which would paint /login).
    setAuthTransition("signout");

    // Allow one paint of the overlay before tearing down the session.
    await new Promise<void>((resolve) => requestAnimationFrame(() => resolve()));

    const { logout, idToken, refreshToken } = useAuthStore.getState();

    if (refreshToken) {
      try {
        await authAPI.logout(refreshToken);
      } catch {
        /* ignore backend logout failure before clearing client session */
      }
    }
    logout();
    await oidcLogout(idToken);
  }, []);
}

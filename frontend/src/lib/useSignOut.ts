import { useCallback } from "react";
import { useAuthStore } from "../store/authStore";
import { oidcLogout } from "../lib/oidcClient";
import { authAPI } from "../services/api";

/**
 * Signs the user out of the local hub session and redirects through Keycloak SLO.
 */
export function useSignOut() {
  const { logout, idToken, refreshToken } = useAuthStore();

  return useCallback(async () => {
    if (refreshToken) {
      try {
        await authAPI.logout(refreshToken);
      } catch {
        /* ignore backend logout failure before clearing client session */
      }
    }
    logout();
    await oidcLogout(idToken);
  }, [idToken, logout, refreshToken]);
}

import { useEffect, useRef, useState } from "react";
import { useNavigate, useLocation } from "react-router-dom";
import { handleOidcCallback } from "../lib/oidcClient";
import { authAPI } from "../services/api";
import { useAuthStore } from "../store/authStore";
import { AuthTransitionScreen } from "../components/AuthTransitionScreen";
import { clearAuthTransition, setAuthTransition } from "../lib/authTransition";

export default function OIDCCallbackPage() {
  const navigate = useNavigate();
  const location = useLocation();
  const { setTokens, setUser, setIdToken } = useAuthStore();
  const processed = useRef(false);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);

  useEffect(() => {
    setAuthTransition("signin");
  }, []);

  useEffect(() => {
    if (processed.current) return;
    processed.current = true;

    (async () => {
      try {
        const params = new URLSearchParams(location.search);
        if (!params.has("code") && !params.has("state")) {
          clearAuthTransition();
          navigate("/login", { replace: true });
          return;
        }

        const oidcUser = await handleOidcCallback();
        if (!oidcUser?.id_token) {
          throw new Error("No id_token received from identity provider.");
        }

        const { data } = await authAPI.exchangeOidc(oidcUser.id_token);

        setIdToken(oidcUser.id_token);
        setTokens(data.access, data.refresh);
        setUser(data.user);

        clearAuthTransition();
        navigate("/launcher", { replace: true });
      } catch (err: any) {
        console.error("OIDC callback error:", err);
        const detail =
          err?.response?.data?.detail ||
          err?.response?.data?.error ||
          (typeof err?.message === "string" && !err.message.startsWith("Request failed")
            ? err.message
            : null);
        clearAuthTransition();
        setErrorMessage(
          detail ||
            "Sign-in could not be completed. If your identity provider login worked, ask an administrator to provision your account in the financial system."
        );
      }
    })();
  }, [location.search, navigate, setTokens, setUser, setIdToken]);

  return (
    <AuthTransitionScreen
      mode={errorMessage ? null : "signin"}
      error={errorMessage}
      onErrorDismiss={() => navigate("/login", { replace: true })}
    />
  );
}

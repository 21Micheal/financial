import { useState, useEffect } from "react";
import { useNavigate } from "react-router-dom";
import { useAuthStore } from "../store/authStore";
import { oidcLogin } from "../lib/oidcClient";
import { clearAuthTransition, setAuthTransition } from "../lib/authTransition";
import logo from "../assets/fse-logo.png";

const FEATURES = ["Streamlined Operations", "Real-Time Insights", "Enhanced Productivity"];
const YEAR = new Date().getFullYear();

type IconProps = { size?: number };

const CheckIcon = ({ size = 14 }: IconProps) => (
  <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="3" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
    <path d="M5 12.5l4.5 4.5L19 7.5" />
  </svg>
);

const AlertIcon = ({ size = 18 }: IconProps) => (
  <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
    <circle cx="12" cy="12" r="9" />
    <path d="M12 7.5v5.5M12 16.5h.01" />
  </svg>
);

const LoginIcon = ({ size = 22 }: IconProps) => (
  <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
    <path d="M14 4h4a2 2 0 012 2v12a2 2 0 01-2 2h-4" />
    <path d="M10 8l4 4-4 4M14 12H4" />
  </svg>
);

export default function LoginPage() {
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);
  const [showHelp, setShowHelp] = useState(false);

  const navigate = useNavigate();
  const { isAuthenticated } = useAuthStore();

  // Landed from Keycloak SLO (or mid-logout) — drop the transition overlay once.
  useEffect(() => {
    clearAuthTransition();
  }, []);

  // Check for existing local session on mount (tab duplication)
  useEffect(() => {
    if (isAuthenticated) {
      // Already have valid local tokens, redirect to launcher
      navigate("/launcher");
    }
  }, [isAuthenticated, navigate]);

  const handleKeycloakLogin = async () => {
    setError("");
    setLoading(true);
    setAuthTransition("signin");
    try {
      await oidcLogin();
    } catch {
      clearAuthTransition();
      setError("Could not reach the identity provider. Please contact IT support.");
      setLoading(false);
    }
  };

  const handleMicrosoftLogin = async () => {
    setError("");
    setLoading(true);
    setAuthTransition("signin");
    try {
      // Microsoft login via Keycloak identity provider
      await oidcLogin("microsoft");
    } catch {
      clearAuthTransition();
      setError("Could not reach Microsoft identity provider. Please contact IT support.");
      setLoading(false);
    }
  };

  const primaryBtn =
    "flex h-[clamp(42px,6vh,52px)] w-full items-center justify-center gap-3 text-[clamp(16px,2vh,18px)] font-semibold text-white " +
    "[background:linear-gradient(180deg,#1a84c7_0%,#0d5fa3_100%)] shadow-[0_10px_22px_rgba(13,95,163,0.28)] " +
    "transition enabled:hover:shadow-[0_12px_26px_rgba(13,95,163,0.36)] enabled:active:translate-y-px " +
    "disabled:cursor-wait disabled:opacity-60";

  const secondaryBtn =
    "flex h-[clamp(42px,6vh,52px)] w-full items-center justify-center gap-3 border-[1.5px] border-[#d6dee9] bg-white " +
    "text-[clamp(16px,2vh,18px)] font-semibold text-[#0b2545] transition " +
    "enabled:hover:border-[#1a84c7] enabled:hover:bg-[#f6fafe] enabled:hover:shadow-[0_6px_16px_rgba(13,95,163,0.12)] " +
    "enabled:active:translate-y-px disabled:cursor-wait disabled:opacity-60";

  return (
    <div className="grid h-dvh place-items-center overflow-hidden px-[clamp(12px,2vw,24px)] py-[clamp(10px,3vh,40px)] [background:radial-gradient(1200px_600px_at_100%_0%,rgba(26,132,199,0.35),transparent_60%),radial-gradient(900px_500px_at_0%_100%,rgba(26,132,199,0.12),transparent_60%),linear-gradient(135deg,#eef4fb_0%,#dfeaf7_100%)]">
      <main className="grid h-auto max-h-full w-[min(1180px,100%)] max-w-[620px] grid-cols-1 overflow-hidden bg-white shadow-[0_30px_80px_rgba(13,52,99,0.18),0_2px_6px_rgba(13,52,99,0.06)] lg:h-full lg:max-h-[720px] lg:max-w-none lg:grid-cols-[45%_55%]">
        {/* ---------------- Sign-in panel ---------------- */}
        <section className="relative flex min-h-0 flex-col overflow-y-auto px-[22px] pb-[clamp(10px,2.2vh,22px)] pt-[clamp(18px,4.6vh,44px)] [background:radial-gradient(500px_220px_at_0%_100%,rgba(26,132,199,0.08),transparent_70%),#fff] sm:px-[clamp(26px,4vw,56px)] lg:overflow-visible">
          <header className="mb-[clamp(14px,3.4vh,32px)] flex items-center gap-[clamp(12px,2vh,20px)]">
            <img
              src={logo}
              alt="FSE — Flaxem System Enterprises Ltd"
              className="h-[clamp(40px,7.2vh,62px)] w-auto"
            />
            <div className="w-0.5 self-stretch bg-[#d6dee9]" />
            <div>
              <div className="text-[clamp(19px,3vh,25px)] font-extrabold leading-[1.1] tracking-[-0.5px] text-[#0b2545]">
                FSE Financial Hub
              </div>
              <div className="text-[clamp(12px,1.7vh,15px)] text-[#33415c]">
                Flaxem System Enterprises Ltd
              </div>
            </div>
          </header>

          <h1 className="m-0 text-[clamp(26px,4.8vh,40px)] font-extrabold leading-[1.1] tracking-[-1px] text-[#0b2545]">
            Welcome Back!
          </h1>
          <p className="mt-[clamp(6px,1.2vh,10px)] max-w-[440px] text-[clamp(14px,1.9vh,16px)] leading-[1.45] text-[#5b6b82]">
            Sign in to access your organization&apos;s connected business systems.
          </p>
          <div className="mb-[clamp(12px,2.8vh,24px)] mt-[clamp(10px,2.4vh,20px)] h-[3px] w-24 flex-none [background:linear-gradient(90deg,#1a84c7,#e3192a)]" />

          {error && (
            <div
              role="alert"
              className="mb-[clamp(10px,2.2vh,20px)] flex items-start gap-2.5 border border-[#f7c3c9] bg-[#fdecee] px-3.5 py-2.5 text-sm text-[#a8101e]"
            >
              <span className="mt-px flex-none">
                <AlertIcon />
              </span>
              <span>{error}</span>
            </div>
          )}

          <div className="mb-[clamp(10px,2.2vh,20px)] flex items-center gap-3 bg-[#eef6fc] px-3.5 py-2.5 text-sm text-[#33415c]">
            <span
              className="grid h-[26px] w-[26px] flex-none place-items-center rounded-full bg-[#d4eef5] text-[#0d5fa3]"
              aria-hidden="true"
            >
              <CheckIcon />
            </span>
            Your organization uses secure single sign-on.
          </div>

          <div className="grid gap-[clamp(10px,1.8vh,14px)]">
            <button
              type="button"
              onClick={handleKeycloakLogin}
              disabled={loading}
              className={primaryBtn}
            >
              {loading ? (
                <span
                  className="h-5 w-5 animate-spin rounded-full border-[2.5px] border-white/40 border-t-white"
                  aria-hidden="true"
                />
              ) : (
                <LoginIcon />
              )}
              {loading ? "Connecting…" : "Sign in via corporate SSO"}
            </button>

            <button
              type="button"
              onClick={handleMicrosoftLogin}
              disabled={loading}
              className={secondaryBtn}
            >
              {loading ? (
                <span
                  className="h-5 w-5 animate-spin rounded-full border-[2.5px] border-[#0b2545]/20 border-t-[#0d5fa3]"
                  aria-hidden="true"
                />
              ) : (
                <span className="grid h-5 w-5 grid-cols-2 gap-0.5" aria-hidden="true">
                  <i className="bg-[#f35325]" />
                  <i className="bg-[#81bc06]" />
                  <i className="bg-[#05a6f0]" />
                  <i className="bg-[#ffba08]" />
                </span>
              )}
              {loading ? "Connecting…" : "Continue with Microsoft"}
            </button>
          </div>

          <div className="mt-[clamp(10px,2.2vh,20px)] flex justify-center">
            <button
              type="button"
              onClick={() => setShowHelp((s) => !s)}
              className="border-0 bg-transparent p-0 text-[clamp(14px,1.8vh,16px)] font-medium text-[#0d5fa3] hover:underline"
            >
              Need help signing in?
            </button>
          </div>
          {showHelp && (
            <p className="mt-[clamp(10px,2.2vh,20px)] bg-[#eef6fc] px-3.5 py-2.5 text-sm text-[#33415c]">
              Access is managed by your organization. You may be redirected to your identity
              provider to complete sign-in. If you have trouble, contact IT support.
            </p>
          )}

          <footer className="mt-auto pt-[clamp(8px,2.4vh,36px)] text-center text-[clamp(12px,1.6vh,14px)] text-[#5b6b82]">
            © {YEAR} Flaxem System Enterprises Ltd. All rights reserved.
          </footer>
        </section>

        {/* ---------------- Showcase ---------------- */}
        <section
          aria-hidden="true"
          className="relative hidden min-h-0 flex-col overflow-hidden px-[clamp(28px,4vw,56px)] pt-[clamp(22px,7.5vh,72px)] text-white [background:radial-gradient(700px_400px_at_90%_10%,rgba(255,255,255,0.14),transparent_60%),linear-gradient(160deg,#1f8fd6_0%,#0d5fa3_55%,#0a4a85_100%)] lg:flex"
        >
          {/* decorative dots */}
          <div className="absolute right-10 top-[clamp(12px,3vh,32px)] h-[52px] w-[110px] [background-image:radial-gradient(rgba(255,255,255,0.35)_2px,transparent_2.5px)] [background-size:18px_18px]" />
          <div className="absolute bottom-[30px] right-10 h-[52px] w-[110px] [background-image:radial-gradient(rgba(255,255,255,0.35)_2px,transparent_2.5px)] [background-size:18px_18px]" />
          {/* decorative waves */}
          <div className="absolute -right-[520px] -top-[420px] h-[900px] w-[900px] rounded-full border-2 border-white/10" />
          <div className="absolute -bottom-[520px] -left-[200px] h-[700px] w-[1100px] rounded-full border-2 border-[rgba(127,227,255,0.18)]" />

          <h2 className="relative m-0 max-w-[560px] text-[clamp(24px,4.4vh,40px)] font-extrabold leading-[1.15] tracking-[-1px]">
            Effortlessly manage your finances and <span className="text-[#7fe3ff]">operations</span>.
          </h2>
          <p className="relative mb-[clamp(12px,2.8vh,24px)] mt-[clamp(8px,2vh,16px)] max-w-[480px] text-[clamp(14px,2vh,17px)] leading-[1.45] text-white/90">
            A powerful, secure and easy-to-use financial systems hub for a more productive workplace.
          </p>
          <ul className="relative m-0 grid list-none gap-[clamp(8px,1.7vh,14px)] p-0 text-[clamp(14px,1.9vh,16px)]">
            {FEATURES.map((f) => (
              <li key={f} className="flex items-center gap-4">
                <span className="grid h-[clamp(22px,3vh,28px)] w-[clamp(22px,3vh,28px)] place-items-center rounded-full bg-[#5cc8f5] text-white">
                  <CheckIcon />
                </span>
                {f}
              </li>
            ))}
          </ul>

          {/* Dashboard mock-up: fixed size, scaled to fit the room at the bottom */}
          <div className="relative mb-[clamp(18px,4vh,40px)] mt-auto h-[260px] w-[560px] flex-none origin-bottom-left scale-[0.76] text-[#0f1c33] [@media(max-height:540px)]:hidden [@media(max-height:640px)]:h-[188px] [@media(max-height:640px)]:scale-[0.55] [@media(max-height:760px)]:h-[226px] [@media(max-height:760px)]:scale-[0.66] [@media(max-width:1200px)]:h-[226px] [@media(max-width:1200px)]:scale-[0.66]">
            <div className="absolute bottom-0 left-0 flex w-[470px] -rotate-[4deg] gap-3.5 rounded-[18px] bg-white p-[18px] shadow-[0_24px_50px_rgba(5,30,70,0.35)]">
              <div className="flex w-[34px] flex-col items-center gap-3.5 pt-0.5">
                <img src={logo} alt="" className="w-[34px]" />
                {[0, 1, 2, 3].map((i) => (
                  <i key={i} className="h-4 w-4 rounded border-2 border-[#b9c6d8]" />
                ))}
              </div>
              <div className="min-w-0 flex-1">
                <div className="mb-3 text-[13px] font-bold">FSE Financial Hub</div>
                <div className="mb-3 grid grid-cols-3 gap-2">
                  <div className="rounded-[10px] px-2.5 py-2 text-white [background:linear-gradient(135deg,#1a84c7,#4aa8e3)]">
                    <small className="block text-[10px]">Requisitions</small>
                    <b className="text-lg">2,540</b>
                  </div>
                  <div className="rounded-[10px] bg-[#ece8ff] px-2.5 py-2 text-[#3b2b8f]">
                    <small className="block text-[10px]">Active Staff</small>
                    <b className="text-lg">1,280</b>
                  </div>
                  <div className="rounded-[10px] bg-[#dcf7ef] px-2.5 py-2 text-[#0e6b4c]">
                    <small className="block text-[10px]">Departments</small>
                    <b className="text-lg">24</b>
                  </div>
                </div>
                <div className="rounded-[10px] border border-[#edf1f6] px-3 pb-1.5 pt-2.5">
                  <small className="text-[11px] font-bold">Operations Overview</small>
                  <svg viewBox="0 0 300 90" preserveAspectRatio="none" className="mt-1.5 block h-[90px] w-full">
                    <defs>
                      <linearGradient id="area" x1="0" y1="0" x2="0" y2="1">
                        <stop offset="0" stopColor="#1a84c7" stopOpacity=".25" />
                        <stop offset="1" stopColor="#1a84c7" stopOpacity="0" />
                      </linearGradient>
                    </defs>
                    <path
                      d="M0 78 L40 62 L75 66 L110 44 L150 56 L185 30 L220 40 L255 18 L300 6 L300 90 L0 90Z"
                      fill="url(#area)"
                    />
                    <polyline
                      points="0,78 40,62 75,66 110,44 150,56 185,30 220,40 255,18 300,6"
                      fill="none"
                      stroke="#1a84c7"
                      strokeWidth="2.5"
                    />
                  </svg>
                  <div className="flex justify-between text-[9px] text-[#5b6b82]">
                    <span>Jan</span><span>Feb</span><span>Mar</span><span>Apr</span><span>May</span><span>Jun</span>
                  </div>
                </div>
              </div>
            </div>

            <div className="absolute -top-1.5 left-[330px] w-[300px] rotate-[4deg] rounded-2xl bg-white px-[18px] py-4 shadow-[0_20px_44px_rgba(5,30,70,0.3)]">
              <div className="mb-2.5 flex items-baseline justify-between text-sm">
                <b>System Activity</b>
                <span className="text-[11px] text-[#0d5fa3]">View All →</span>
              </div>
              {[
                ["#7c5cff", "New Requisition Submitted", "2m ago"],
                ["#e3192a", "Approval Completed", "5m ago"],
                ["#16b47a", "Stock Issued", "10m ago"],
                ["#16b47a", "Report Generated", "15m ago"],
              ].map(([color, text, time]) => (
                <div
                  key={text}
                  className="grid grid-cols-[10px_1fr_auto] items-center gap-2.5 py-1.5 text-[12.5px]"
                >
                  <i className="h-[9px] w-[9px] rounded-full" style={{ background: color }} />
                  <span>{text}</span>
                  <small className="text-[10.5px] text-[#5b6b82]">{time}</small>
                </div>
              ))}
            </div>

            <div className="absolute -bottom-3.5 left-[450px] grid w-[170px] rotate-[3deg] justify-items-center gap-1.5 rounded-2xl bg-white px-3.5 pb-3 pt-4 text-[13px] font-semibold shadow-[0_20px_44px_rgba(5,30,70,0.3)]">
              <svg viewBox="0 0 64 64" className="h-[84px] w-[84px]">
                <circle cx="32" cy="32" r="26" fill="none" stroke="#e6eef7" strokeWidth="7" />
                <circle
                  cx="32"
                  cy="32"
                  r="26"
                  fill="none"
                  stroke="url(#ring)"
                  strokeWidth="7"
                  strokeLinecap="round"
                  strokeDasharray={`${0.92 * 163.4} 163.4`}
                  transform="rotate(-90 32 32)"
                />
                <defs>
                  <linearGradient id="ring">
                    <stop offset="0" stopColor="#1a84c7" />
                    <stop offset="1" stopColor="#3dd6c6" />
                  </linearGradient>
                </defs>
                <text x="32" y="37" textAnchor="middle" fill="#0b2545" fontSize="13" fontWeight="800">
                  92%
                </text>
              </svg>
              <span>System Uptime</span>
            </div>
          </div>
        </section>
      </main>
    </div>
  );
}
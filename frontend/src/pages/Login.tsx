import { useEffect, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { useAuth, type LoginStep } from "@/auth/AuthContext";
import { Button } from "@/components/Button";
import { Input } from "@/components/Input";
import { authApi, type AccountChoice, type LoginPendingOut, type LoginRequestStatus } from "@/api/auth";
import { LOGOUT_REASON_KEY } from "@/api/client";

const ACCOUNTS_CACHE_KEY = "hs_otp_accounts_cache";
const POLL_EVERY_MS = 4000;

type Step = "mobile" | "otp" | "choose-account" | "awaiting-approval";

// Audit #20: length-only checks (`length < 10`, `length < 4`) let obviously
// invalid input reach the backend (letters, wrong digit counts, an OTP
// UI describes as 6 digits accepting 4). Backend validation stays
// authoritative; this only stops a doomed request before it's sent.
const MOBILE_RE = /^\d{10}$/;
const OTP_RE = /^\d{6}$/;

export function Login() {
  const { requestOtp, verifyOtp, selectAccount, completeLogin } = useAuth();
  const navigate = useNavigate();

  // Fix #4: if a page reload happens mid multi-account selection, restore
  // straight to the picker (the otp_session_token itself is restored by
  // AuthContext from sessionStorage) instead of forcing the OTP re-send.
  const [step, setStep] = useState<Step>(() => {
    const cached = sessionStorage.getItem(ACCOUNTS_CACHE_KEY);
    return cached ? "choose-account" : "mobile";
  });
  const [mobile, setMobile] = useState("");
  const [otp, setOtp] = useState("");
  const [accounts, setAccounts] = useState<AccountChoice[]>(() => {
    const cached = sessionStorage.getItem(ACCOUNTS_CACHE_KEY);
    return cached ? (JSON.parse(cached) as AccountChoice[]) : [];
  });
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const [devOtp, setDevOtp] = useState<string | null>(null);
  // Manager login waiting for the Admin/Sub-admin (user-requested).
  const [pending, setPending] = useState<LoginPendingOut | null>(null);
  const [approvalStatus, setApprovalStatus] = useState<LoginRequestStatus>("PENDING");
  // Why this phone was signed out last time (set by api/client.ts). Read
  // in the initializer, cleared in an effect — StrictMode runs
  // initializers twice, so removing it there would lose it.
  const [signedOutReason] = useState<string | null>(() => {
    try {
      return sessionStorage.getItem(LOGOUT_REASON_KEY);
    } catch {
      return null;
    }
  });
  useEffect(() => {
    try { sessionStorage.removeItem(LOGOUT_REASON_KEY); } catch { /* storage unavailable */ }
  }, []);

  useEffect(() => {
    if (step !== "awaiting-approval" || !pending || approvalStatus !== "PENDING") return;
    let stopped = false;
    const timer = window.setInterval(async () => {
      try {
        const { data } = await authApi.loginRequestStatus(pending.poll_token);
        if (stopped) return;
        if (data.status === "APPROVED" && data.tokens) {
          stopped = true;
          window.clearInterval(timer);
          await completeLogin(data.tokens);
          sessionStorage.removeItem(ACCOUNTS_CACHE_KEY);
          navigate("/");
        } else if (data.status !== "PENDING") {
          setApprovalStatus(data.status);
        }
      } catch (e) {
        const status = (e as { response?: { status?: number } })?.response?.status;
        if (status === 401 || status === 404 || status === 409) {
          setApprovalStatus("EXPIRED");
        } // otherwise a network blip — keep trying
      }
    }, POLL_EVERY_MS);
    return () => {
      stopped = true;
      window.clearInterval(timer);
    };
  }, [step, pending, approvalStatus, completeLogin, navigate]);

  function afterLoginStep(result: LoginStep) {
    if (result.kind === "done") {
      sessionStorage.removeItem(ACCOUNTS_CACHE_KEY);
      navigate("/");
    } else if (result.kind === "accounts") {
      setAccounts(result.accounts);
      setStep("choose-account");
    } else {
      setPending(result.pending);
      setApprovalStatus("PENDING");
      setStep("awaiting-approval");
    }
  }

  async function handleSendAgain() {
    if (!pending) return;
    setError(null);
    setLoading(true);
    try {
      const { data } = await authApi.resendLoginRequest(pending.poll_token);
      setPending(data);
      setApprovalStatus("PENDING");
    } catch (e) {
      setError(errorMessage(e, "Couldn't send the request again. Log in again."));
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    if (accounts.length > 0) {
      sessionStorage.setItem(ACCOUNTS_CACHE_KEY, JSON.stringify(accounts));
    }
  }, [accounts]);

  async function handleRequestOtp() {
    setError(null);
    setLoading(true);
    try {
      const dev = await requestOtp(mobile);
      if (dev) {
        setDevOtp(dev);
        setOtp(dev);
      }
      setStep("otp");
    } catch (e) {
      setError(errorMessage(e, "Could not send OTP. Try again in a moment."));
    } finally {
      setLoading(false);
    }
  }

  async function handleVerifyOtp() {
    setError(null);
    setLoading(true);
    try {
      afterLoginStep(await verifyOtp(mobile, otp));
    } catch (e) {
      setError(errorMessage(e, "That code didn't work. Check it and try again."));
    } finally {
      setLoading(false);
    }
  }

  async function handleChooseAccount(userId: string) {
    setError(null);
    setLoading(true);
    try {
      afterLoginStep(await selectAccount(userId));
    } catch (e) {
      setError(errorMessage(e, "Couldn't log in to that account."));
      // The OTP session token is short-lived (10 min) — if it expired
      // between page-load and click, don't leave the user stuck.
      const status = (e as { response?: { status?: number } })?.response?.status;
      if (status === 401) {
        sessionStorage.removeItem(ACCOUNTS_CACHE_KEY);
        setStep("mobile");
      }
    } finally {
      setLoading(false);
    }
  }

  return (
    <div className="min-h-screen flex items-center justify-center bg-paper px-4">
      <div className="w-full max-w-sm">
        <div className="flex flex-col items-center mb-8">
          <img src="/logo.png" alt="THE MANAGER" className="w-40 h-40 rounded-full mb-3" />
          <h1 className="text-2xl font-bold text-navy tracking-wide">THE MANAGER</h1>
          <p className="mt-2 text-navy text-xs font-bold uppercase tracking-wide">
            Make Your Life Easy
          </p>
        </div>

        {step === "mobile" && (
          <div className="space-y-4">
            {signedOutReason && (
              <p className="rounded border border-warning bg-warning/10 px-3 py-2 text-sm text-ink">{signedOutReason}</p>
            )}
            <Input
              label="Mobile number"
              labelClassName="font-semibold text-navy text-base"
              type="tel"
              inputMode="numeric"
              autoComplete="tel"
              placeholder="10-digit mobile number"
              value={mobile}
              onChange={(e) => setMobile(e.target.value.replace(/\D/g, "").slice(0, 10))}
              autoFocus
            />
            {error && <p className="text-sm text-danger">{error}</p>}
            <Button className="w-full" loading={loading} disabled={!MOBILE_RE.test(mobile)} onClick={handleRequestOtp}>
              Send code
            </Button>
            <p className="text-sm font-semibold text-navy text-center">New here?</p>
            <Link
              to="/signup"
              className="block w-full text-center px-4 py-2 rounded text-sm font-semibold uppercase tracking-wide border-2 border-navy text-navy hover:bg-navy hover:text-white transition-colors"
            >
              Create an account
            </Link>
          </div>
        )}

        {step === "otp" && (
          <div className="space-y-4">
            <p className="text-sm text-navy-muted">Enter the code sent to {mobile}.</p>
            {devOtp && (
              <div
                data-testid="dev-otp-banner"
                className="rounded border border-amber-300 bg-amber-50 px-3 py-2 text-sm text-amber-800"
              >
                <span className="font-semibold">SMS not active yet:</span> your code is{" "}
                <span className="font-mono font-bold tracking-widest">{devOtp}</span> (auto-filled below).
              </div>
            )}
            <Input
              label="Verification code"
              type="text"
              inputMode="numeric"
              // Lets the mobile OS/browser auto-suggest the code straight from
              // the incoming SMS (iOS Safari + Android Chrome both support
              // this) — the closest real equivalent to "save password" this
              // OTP-only login flow has.
              autoComplete="one-time-code"
              placeholder="6-digit code"
              value={otp}
              onChange={(e) => setOtp(e.target.value.replace(/\D/g, "").slice(0, 6))}
              autoFocus
            />
            {error && <p className="text-sm text-danger">{error}</p>}
            <Button className="w-full" loading={loading} disabled={!OTP_RE.test(otp)} onClick={handleVerifyOtp}>
              Verify &amp; continue
            </Button>
            <button className="text-sm text-navy-muted underline" onClick={() => setStep("mobile")}>
              Use a different number
            </button>
          </div>
        )}

        {step === "choose-account" && (
          <div className="space-y-3">
            <p className="text-sm text-navy-muted">
              This number is linked to more than one account. Choose which one to continue with.
            </p>
            {accounts.map((acc) => (
              <button
                key={acc.user_id}
                onClick={() => handleChooseAccount(acc.user_id)}
                disabled={loading}
                className="w-full text-left px-4 py-3 border border-line rounded hover:border-navy transition-colors"
              >
                <div className="font-medium text-ink">{acc.full_name}</div>
                <div className="text-xs text-navy-muted">
                  {acc.society_name ?? "Platform"} — {acc.roles.join(", ")}
                </div>
                {acc.needs_approval && (
                  <div className="mt-1 text-xs font-medium text-warning">Admin approval needed on this phone</div>
                )}
              </button>
            ))}
            {error && <p className="text-sm text-danger">{error}</p>}
          </div>
        )}

        {step === "awaiting-approval" && pending && (
          <div className="space-y-4" data-testid="awaiting-approval">
            {approvalStatus === "PENDING" && (
              <>
                <p className="text-sm font-semibold text-navy">Waiting for your Admin to allow this phone…</p>
                <p className="text-sm text-navy-muted">
                  This is a new phone for your Manager account
                  {pending.society_name ? ` at ${pending.society_name}` : ""}. Your Admin or a Sub-admin has been
                  asked to allow it — this screen continues by itself once they do.
                </p>
                <p className="text-xs text-navy-muted">
                  The request expires at{" "}
                  {new Date(pending.expires_at).toLocaleTimeString("en-IN", { hour: "2-digit", minute: "2-digit" })}.
                  Allowing this phone signs your Manager account out of any other phone.
                </p>
              </>
            )}
            {approvalStatus === "DENIED" && (
              <p className="text-sm text-danger">Your Admin didn't allow this phone. Ask them, then send the request again.</p>
            )}
            {(approvalStatus === "EXPIRED" || approvalStatus === "REVOKED") && (
              <p className="text-sm text-danger">The request expired before anyone allowed it. You can send it again.</p>
            )}
            {error && <p className="text-sm text-danger">{error}</p>}
            {approvalStatus !== "PENDING" && (
              <Button className="w-full" loading={loading} onClick={handleSendAgain}>Send request again</Button>
            )}
            <button
              className="text-sm text-navy-muted underline"
              onClick={() => { setPending(null); setStep("mobile"); }}
            >
              Cancel
            </button>
          </div>
        )}

        <p className="text-xs text-navy-muted text-center mt-8">
          <Link to="/about" className="underline">About</Link>
          {" · "}
          {/* Delete Account isn't a separate footer link — it's reachable
              by opening Privacy Policy and scrolling to its bottom
              (user-requested), not called out here on its own. */}
          <Link to="/privacy-policy" className="underline">Privacy Policy</Link>
        </p>
      </div>
    </div>
  );
}

function errorMessage(e: unknown, fallback: string): string {
  const detail = (e as { response?: { data?: { detail?: string } } })?.response?.data?.detail;
  return typeof detail === "string" ? detail : fallback;
}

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
  const { requestOtp, verifyOtp, selectAccount, completeLogin, requestAllApprovals } = useAuth();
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
  // Manager login waiting for the Admin/Sub-admin (user-requested) — one
  // row per society asked (several after "Ask approval for all").
  const [waitList, setWaitList] = useState<WaitItem[]>([]);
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

  const waitingKey = waitList.filter((w) => w.status === "PENDING").map((w) => w.pollToken).join("|");
  useEffect(() => {
    if (step !== "awaiting-approval" || !waitingKey) return;
    let stopped = false;
    const timer = window.setInterval(async () => {
      for (const item of waitList.filter((w) => w.status === "PENDING")) {
        try {
          const { data } = await authApi.loginRequestStatus(item.pollToken);
          if (stopped) return;
          if (data.status === "APPROVED" && data.tokens) {
            // The first society that allows this phone opens; the others
            // can be reached later from "Switch society".
            stopped = true;
            window.clearInterval(timer);
            await completeLogin(data.tokens);
            sessionStorage.removeItem(ACCOUNTS_CACHE_KEY);
            navigate("/");
            return;
          }
          if (data.status !== "PENDING") updateWait(item.pollToken, { status: data.status });
        } catch (e) {
          const status = (e as { response?: { status?: number } })?.response?.status;
          if (status === 401 || status === 404 || status === 409) updateWait(item.pollToken, { status: "EXPIRED" });
          // otherwise a network blip — keep trying
        }
      }
    }, POLL_EVERY_MS);
    return () => {
      stopped = true;
      window.clearInterval(timer);
    };
    // waitingKey captures which requests are still being polled.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [step, waitingKey, completeLogin, navigate]);

  function updateWait(pollToken: string, patch: Partial<WaitItem>) {
    setWaitList((prev) => prev.map((w) => (w.pollToken === pollToken ? { ...w, ...patch } : w)));
  }

  function waitFor(items: WaitItem[]) {
    setWaitList(items);
    setStep("awaiting-approval");
  }

  function afterLoginStep(result: LoginStep) {
    if (result.kind === "done") {
      sessionStorage.removeItem(ACCOUNTS_CACHE_KEY);
      navigate("/");
    } else if (result.kind === "accounts") {
      setAccounts(result.accounts);
      setStep("choose-account");
    } else {
      waitFor([fromPending(result.pending)]);
    }
  }

  async function handleAskAll() {
    const ids = accounts.filter((a) => a.needs_approval).map((a) => a.user_id);
    setError(null);
    setLoading(true);
    try {
      const items = await requestAllApprovals(ids);
      waitFor(
        items
          .filter((i) => i.status === "PENDING" && i.poll_token)
          .map((i) => ({
            pollToken: i.poll_token as string, societyName: i.society_name,
            expiresAt: i.expires_at ?? "", status: "PENDING" as LoginRequestStatus,
          })),
      );
    } catch (e) {
      setError(errorMessage(e, "Couldn't send the requests. Log in again."));
      const status = (e as { response?: { status?: number } })?.response?.status;
      if (status === 401) {
        sessionStorage.removeItem(ACCOUNTS_CACHE_KEY);
        setStep("mobile");
      }
    } finally {
      setLoading(false);
    }
  }

  async function handleSendAgain(item: WaitItem) {
    setError(null);
    setLoading(true);
    try {
      const { data } = await authApi.resendLoginRequest(item.pollToken);
      setWaitList((prev) => prev.map((w) => (w.pollToken === item.pollToken ? fromPending(data) : w)));
    } catch (e) {
      setError(errorMessage(e, "Couldn't send the request again. Log in again."));
    } finally {
      setLoading(false);
    }
  }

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
            {accounts.filter((acc) => acc.needs_approval).length >= 2 && (
              <div className="rounded border border-navy/30 bg-navy/5 p-3 space-y-2">
                <p className="text-xs text-navy-muted">
                  Manage more than one society? Ask every society's Admin to allow this phone in one go — you can then move
                  between them from "Switch society" without a new OTP.
                </p>
                <Button className="w-full" loading={loading} onClick={handleAskAll}>
                  Ask approval for all ({accounts.filter((acc) => acc.needs_approval).length})
                </Button>
              </div>
            )}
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

        {step === "awaiting-approval" && waitList.length > 0 && (
          <div className="space-y-4" data-testid="awaiting-approval">
            <p className="text-sm font-semibold text-navy">
              {waitList.length > 1 ? "Waiting for your Admins to allow this phone…" : "Waiting for your Admin to allow this phone…"}
            </p>
            <p className="text-sm text-navy-muted">
              This is a new phone for your Manager account. The Admin or a Sub-admin of each society has been asked to
              allow it — this screen continues by itself as soon as one does. Allowing this phone signs your Manager
              account out of any other phone.
            </p>
            <div className="space-y-2">
              {waitList.map((w) => (
                <div key={w.pollToken} className="rounded border border-line bg-white p-3 text-sm" data-testid="wait-item">
                  <div className="flex items-center justify-between gap-2">
                    <span className="font-medium text-ink">{w.societyName ?? "Society"}</span>
                    <span className={`text-xs font-medium ${w.status === "PENDING" ? "text-warning" : "text-danger"}`}>
                      {WAIT_STATUS_LABEL[w.status]}
                    </span>
                  </div>
                  {w.status === "PENDING" && w.expiresAt && (
                    <p className="text-xs text-navy-muted mt-1">
                      Expires at {new Date(w.expiresAt).toLocaleTimeString("en-IN", { hour: "2-digit", minute: "2-digit" })}
                    </p>
                  )}
                  {w.status !== "PENDING" && (
                    <button className="text-xs text-navy underline mt-1" disabled={loading} onClick={() => handleSendAgain(w)}>
                      Send request again
                    </button>
                  )}
                </div>
              ))}
            </div>
            {error && <p className="text-sm text-danger">{error}</p>}
            <button
              className="text-sm text-navy-muted underline"
              onClick={() => { setWaitList([]); setStep("mobile"); }}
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

interface WaitItem {
  pollToken: string;
  societyName: string | null;
  expiresAt: string;
  status: LoginRequestStatus;
}

const WAIT_STATUS_LABEL: Record<LoginRequestStatus, string> = {
  PENDING: "Waiting…",
  APPROVED: "Allowed",
  DENIED: "Not allowed",
  EXPIRED: "Expired",
  REVOKED: "Expired",
};

function fromPending(p: LoginPendingOut): WaitItem {
  return { pollToken: p.poll_token, societyName: p.society_name, expiresAt: p.expires_at, status: "PENDING" };
}

function errorMessage(e: unknown, fallback: string): string {
  const detail = (e as { response?: { data?: { detail?: string } } })?.response?.data?.detail;
  return typeof detail === "string" ? detail : fallback;
}

import { useState } from "react";
import axios from "axios";
import { Link } from "react-router-dom";
import { Button } from "@/components/Button";
import { Input } from "@/components/Input";
import { API_BASE_URL } from "@/api/client";
import { authApi, type AccountChoice } from "@/api/auth";
import type { UserProfileOut } from "@/api/users";
import type { WalletOut } from "@/api/payments";

const MOBILE_RE = /^\d{10}$/;
const OTP_RE = /^\d{6}$/;

type Step = "mobile" | "otp" | "choose-account" | "confirm" | "done";

/**
 * Google Play's account-deletion policy (April 2023) requires a web page,
 * reachable without the app installed, where someone can request their
 * account and data be deleted — the in-app flow on the Profile page alone
 * isn't enough. This reuses the same OTP login + DELETE /users/me the app
 * itself uses (there's no other way to prove the requester actually owns
 * the account), but deliberately keeps the access token in local component
 * state only — never AuthContext/tokenStorage — so visiting this page
 * never silently logs the browser into the real app session. A bare axios
 * instance (not the shared apiClient, whose interceptor reads tokenStorage)
 * carries that token explicitly on each call instead.
 */
export function DeleteAccountRequest() {
  const [step, setStep] = useState<Step>("mobile");
  const [mobile, setMobile] = useState("");
  const [otp, setOtp] = useState("");
  const [accounts, setAccounts] = useState<AccountChoice[]>([]);
  const [otpSessionToken, setOtpSessionToken] = useState<string | null>(null);
  const [accessToken, setAccessToken] = useState<string | null>(null);
  const [profile, setProfile] = useState<UserProfileOut | null>(null);
  const [wallet, setWallet] = useState<WalletOut | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const [devOtp, setDevOtp] = useState<string | null>(null);

  async function loadProfileAndWallet(token: string) {
    const auth = { headers: { Authorization: `Bearer ${token}` } };
    const { data: me } = await axios.get<UserProfileOut>(`${API_BASE_URL}/users/me`, auth);
    setProfile(me);
    if (me.roles.includes("RESIDENT")) {
      try {
        const { data: w } = await axios.get<WalletOut>(`${API_BASE_URL}/payments/wallet/me`, auth);
        setWallet(w);
      } catch {
        setWallet(null); // non-fatal — the balance warning is just a courtesy
      }
    }
    setStep("confirm");
  }

  async function handleRequestOtp() {
    setError(null);
    setLoading(true);
    try {
      const { data } = await authApi.requestOtp(mobile);
      if (data.dev_otp) {
        setDevOtp(data.dev_otp);
        setOtp(data.dev_otp);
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
      const { data } = await authApi.verifyOtp(mobile, otp);
      if (data.tokens) {
        setAccessToken(data.tokens.access_token);
        await loadProfileAndWallet(data.tokens.access_token);
      } else if (data.accounts) {
        setOtpSessionToken(data.otp_session_token);
        setAccounts(data.accounts);
        setStep("choose-account");
      }
    } catch (e) {
      setError(errorMessage(e, "That code didn't work. Check it and try again."));
    } finally {
      setLoading(false);
    }
  }

  async function handleChooseAccount(userId: string) {
    if (!otpSessionToken) return;
    setError(null);
    setLoading(true);
    try {
      const { data } = await authApi.selectAccount(otpSessionToken, userId);
      setAccessToken(data.access_token);
      await loadProfileAndWallet(data.access_token);
    } catch (e) {
      setError(errorMessage(e, "Couldn't continue with that account."));
    } finally {
      setLoading(false);
    }
  }

  async function handleDelete() {
    if (!accessToken) return;
    setError(null);
    setLoading(true);
    try {
      await axios.delete(`${API_BASE_URL}/users/me`, { headers: { Authorization: `Bearer ${accessToken}` } });
      setStep("done");
    } catch (e) {
      setError(errorMessage(e, "Couldn't delete your account."));
    } finally {
      setLoading(false);
    }
  }

  const isAdmin = !!profile?.roles.includes("ADMIN");
  const isSubAdmin = !!profile?.roles.includes("SUB_ADMIN");
  const balance = wallet?.balance ?? 0;

  return (
    <div className="min-h-screen flex items-center justify-center bg-paper px-4">
      <div className="w-full max-w-sm">
        <div className="flex flex-col items-center mb-8">
          <img src="/logo.png" alt="Housing Society Manager" className="w-28 h-28 rounded-full mb-3" />
          <h1 className="text-xl font-bold text-navy tracking-wide">Request Account Deletion</h1>
          <p className="text-sm text-navy-muted mt-1 text-center">THE MANAGER — Society Manager</p>
        </div>

        {step === "mobile" && (
          <div className="space-y-4">
            <p className="text-sm text-navy-muted">
              Enter the mobile number your account is registered with. We'll text you a one-time code to confirm
              it's you before deleting anything.
            </p>
            <Input
              label="Mobile number"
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
          </div>
        )}

        {step === "otp" && (
          <div className="space-y-4">
            <p className="text-sm text-navy-muted">Enter the code sent to {mobile}.</p>
            {devOtp && (
              <div className="rounded border border-amber-300 bg-amber-50 px-3 py-2 text-sm text-amber-800">
                <span className="font-semibold">SMS not active yet:</span> your code is{" "}
                <span className="font-mono font-bold tracking-widest">{devOtp}</span>
              </div>
            )}
            <Input
              label="Verification code"
              type="text"
              inputMode="numeric"
              autoComplete="one-time-code"
              placeholder="6-digit code"
              value={otp}
              onChange={(e) => setOtp(e.target.value.replace(/\D/g, "").slice(0, 6))}
              autoFocus
            />
            {error && <p className="text-sm text-danger">{error}</p>}
            <Button className="w-full" loading={loading} disabled={!OTP_RE.test(otp)} onClick={handleVerifyOtp}>
              Verify
            </Button>
            <button className="text-sm text-navy-muted underline" onClick={() => setStep("mobile")}>
              Use a different number
            </button>
          </div>
        )}

        {step === "choose-account" && (
          <div className="space-y-3">
            <p className="text-sm text-navy-muted">
              This number is linked to more than one account. Choose which one to delete.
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
              </button>
            ))}
            {error && <p className="text-sm text-danger">{error}</p>}
          </div>
        )}

        {step === "confirm" && profile && (
          <div className="space-y-4">
            <div className="rounded border border-line bg-white p-3 text-sm">
              <p className="font-medium text-ink">{profile.full_name}</p>
              <p className="text-xs text-navy-muted">{profile.mobile} — {profile.roles.join(", ")}</p>
            </div>

            {isAdmin && (
              <p className="text-sm text-navy-muted">
                This account is currently the Admin of its society — it needs to resign and hand over to a
                successor first (from inside the app) before it can be deleted.
              </p>
            )}
            {!isAdmin && isSubAdmin && (
              <p className="text-sm text-navy-muted">
                This account is currently a Sub-admin — its Admin needs to remove it as Sub-admin first before it
                can be deleted.
              </p>
            )}
            {!isAdmin && !isSubAdmin && (
              <>
                {balance > 0 && (
                  <p className="text-sm text-amber-800 bg-amber-50 border border-amber-300 rounded px-3 py-2">
                    This account has {balance} wallet credit point{balance !== 1 ? "s" : ""} left. Once deleted,
                    this balance can no longer be redeemed — log in to the app to redeem it first if you want to.
                  </p>
                )}
                <p className="text-sm text-navy-muted">
                  This signs the account out of every device immediately and can't be undone. Its name, mobile
                  and email are kept on record for 120 days (the society's record-keeping period) and then
                  permanently removed. See our{" "}
                  <Link to="/privacy-policy" className="text-navy underline">Privacy Policy</Link> for details.
                </p>
                {error && <p className="text-sm text-danger">{error}</p>}
                <Button variant="danger" className="w-full" loading={loading} onClick={handleDelete}>
                  Delete this account
                </Button>
              </>
            )}
          </div>
        )}

        {step === "done" && (
          <div className="space-y-4 text-center">
            <p className="text-sm text-ink">Done — this account has been deleted and signed out everywhere.</p>
            <Link to="/login" className="text-sm text-navy underline">Back to login</Link>
          </div>
        )}

        {step !== "done" && (
          <p className="text-xs text-navy-muted text-center mt-8">
            <Link to="/login" className="underline">Back to login</Link>
            {" · "}
            <Link to="/privacy-policy" className="underline">Privacy Policy</Link>
          </p>
        )}
      </div>
    </div>
  );
}

function errorMessage(e: unknown, fallback: string): string {
  const detail = (e as { response?: { data?: { detail?: string } } })?.response?.data?.detail;
  return typeof detail === "string" ? detail : fallback;
}

import { useState, type ReactNode } from "react";
import axios from "axios";
import { Link } from "react-router-dom";
import { useAuth } from "@/auth/AuthContext";
import { Button } from "@/components/Button";
import { Input } from "@/components/Input";
import { API_BASE_URL } from "@/api/client";
import { authApi, isPending, type AccountChoice } from "@/api/auth";
import type { UserProfileOut } from "@/api/users";
import type { WalletOut } from "@/api/payments";

/**
 * Public, static page — DPDP Act, 2023 (India) compliance (user-requested,
 * alongside About and Delete Account). Reachable logged-out (Login footer)
 * and logged-in (Profile page), so not wrapped in AppShell/ProtectedRoute.
 *
 * Written from what this codebase actually does — see the data-collection
 * table below and the models it's drawn from (identity.py, operations.py,
 * payments.py, notifications.py, showcase_prefill.py) — not boilerplate.
 * It's a developer-drafted starting point: accurate about the app's own
 * data handling, but not a substitute for review by the operating
 * society's own legal counsel before being relied on as a compliance
 * document (the Data Fiduciary and Grievance Officer details below are
 * placeholders the operator must fill in).
 *
 * The actual account-deletion flow (DeleteAccountSection, below) lives at
 * the very bottom of this same page, user-requested — not on the Profile
 * page — which also happens to satisfy Google Play's account-deletion
 * policy: a web resource reachable without the app installed.
 */
export function PrivacyPolicy() {
  const { isAuthenticated } = useAuth();

  return (
    <div className="min-h-screen bg-paper px-4 py-10">
      <div className="w-full max-w-2xl mx-auto space-y-6">
        <div className="text-center mb-2">
          <h1 className="text-2xl font-bold text-navy tracking-wide">Privacy Policy</h1>
          <p className="text-sm text-navy-muted mt-1">
            Under India's Digital Personal Data Protection Act, 2023 (DPDP Act)
          </p>
        </div>

        <div className="rounded border border-amber-300 bg-amber-50 p-4 text-xs text-amber-900">
          This policy describes what this app actually collects and how. It is a starting draft — the society or
          platform operator running this app should have it reviewed by their own legal counsel, and fill in
          their own Data Fiduciary and Grievance Officer details below, before relying on it as their official
          policy.
        </div>

        <Section title="1. Who this applies to">
          <p>
            This Privacy Policy covers THE MANAGER, a housing society management app, and applies to every
            person whose personal data it processes: Residents, Admins, Sub-admins, Managers, Security Guards,
            and Platform Owners, as well as visitors logged at the gate and owners/tenants named as contacts by
            another user. It's written to comply with India's DPDP Act, 2023, alongside the Co-operative
            Societies Act (or equivalent housing society law) and bye-laws your society is itself registered
            and governed under — those set the record-keeping obligations referred to in Sections 6 and 8.
          </p>
        </Section>

        <Section title="2. The Data Fiduciary">
          <p>
            Under the DPDP Act, the entity that decides why and how your personal data is processed is the
            "Data Fiduciary." For this deployment, that is:{" "}
            <span className="italic">
              [Operator to fill in: registered society/management company name, address, and contact email]
            </span>
            .
          </p>
        </Section>

        <Section title="3. What personal data this app collects">
          <ul className="list-disc pl-5 space-y-1.5">
            <li>
              <strong>Identity &amp; contact:</strong> your name, mobile number (used as your login identity —
              login is by SMS OTP, no password), and an optional email.
            </li>
            <li>
              <strong>Profile photo:</strong> optional, for Residents/Admins/Sub-admins/Managers. A
              Resident's photo is only shown to that Resident; an Admin's, Manager's or Sub-admin's photo (if
              they add one) is shown to their society's Residents — see section 5.
            </li>
            <li>
              <strong>Property &amp; address:</strong> which flat/property you own or rent, your society's name
              and address, and (for a Tenant) the owner's name/mobile you provide as a contact.
            </li>
            <li>
              <strong>Visitor records:</strong> if you're logged in at the gate as a visitor, your name, mobile,
              purpose of visit, and photo captured by the Security Guard's device at entry. The Guard's own GPS
              location is recorded with the entry/exit log, for the society's own records — not the visitor's or
              resident's location.
            </li>
            <li>
              <strong>Financial records:</strong> maintenance due amounts, payment records and receipts, wallet
              credit balances, and (for an Admin/Sub-admin) manual accounts-ledger entries.
            </li>
            <li>
              <strong>Complaints, bookings &amp; notices:</strong> complaints you raise, amenity bookings you
              make, and your votes on society proposals.
            </li>
            <li>
              <strong>Push notification data:</strong> if you turn on notifications, your device's browser push
              subscription (not readable as your device's actual address — it's an opaque delivery endpoint).
            </li>
            <li>
              <strong>Device-local data:</strong> if you're offline, writes you make (like a payment or a
              complaint) are queued on your own device until the connection is back — this stays on your device
              and isn't separately collected.
            </li>
          </ul>
        </Section>

        <Section title="4. Why this data is collected (purpose &amp; legal basis)">
          <p>
            Each item above is collected for a specific, society-operations purpose stated at or before the time
            it's collected — maintaining your account and login, running the society's day-to-day operations
            (dues, complaints, visitor entry, amenities, notices), and the legitimate use of a housing society
            running its own records. Your mobile number and OTP-based login is consent you give at signup; you
            can withdraw it at any time by deleting your account (Section 8).
          </p>
        </Section>

        <Section title="5. Who this data is shared with">
          <p>
            Your data is visible within your own society to the roles that need it to do their job (e.g. an
            Admin sees Residents' dues; a Guard logs visitor entries) — never across societies. It is not sold,
            and not shared with advertisers.
          </p>
          <p className="mt-2">
            If you're an Admin, Manager or Sub-admin, your name, mobile number, the Rows/Wings you look after
            (for a Sub-admin) and your profile photo (only if you chose to add one) are shown to Residents of
            your society in their "Administrative Team" list, so they know whom to contact. This stops as soon as you leave that role,
            and you can remove your photo any time from your Profile page.
          </p>
          <p className="mt-2">
            Your society's Admin can let Residents see society-wide financial reports. One of them, the
            flat/house-wise outstanding report, shows each house with unpaid maintenance, the names of the
            Residents linked to it and the amount due, to every Resident of that society. The Admin can switch
            this report (and each of the others) off at any time.
          </p>
          <p className="mt-2">
            One exception: if you choose to use the in-app "Shop Now" feature, your name, mobile, email and
            address/flat details are shared with Showcase, the third-party store that feature links to — only
            when you initiate it, and only what's needed to prefill your delivery details there.
          </p>
        </Section>

        <Section title="6. How long data is kept">
          <p>
            Operational and financial records (payments, complaints, visitor logs, the payment audit trail) are
            kept as part of the society's own ongoing records for as long as required under the Co-operative
            Societies Act (or equivalent housing society law) your society is registered under, and its own
            bye-laws — including after you delete your account. Your personal details specifically follow the
            120-day schedule in Section 8.
          </p>
        </Section>

        <Section title="7. Your rights as a Data Principal">
          <ul className="list-disc pl-5 space-y-1.5">
            <li>
              <strong>Access &amp; correction:</strong> view and edit your own name/email anytime from your
              Profile page. Your mobile number (login identity) can't be self-edited — contact your Admin.
            </li>
            <li>
              <strong>Erasure ("right to be forgotten"):</strong> request deletion of your account at{" "}
              <a href="#delete-account" className="text-navy underline">the bottom of this page</a> at any time
              (Section 8).
            </li>
            <li>
              <strong>Withdraw consent:</strong> deleting your account withdraws your consent to further
              processing of your personal data going forward.
            </li>
            <li>
              <strong>Grievance redressal:</strong> if you have a complaint about how your data is handled,
              contact the Grievance Officer below.
            </li>
          </ul>
        </Section>

        <Section title="8. Deleting your account">
          <p>
            Requesting deletion (at <a href="#delete-account" className="text-navy underline">the bottom of
            this page</a>) is never a hard delete of the society's records — your past complaints, payments and
            visitor logs stay as part of the society's operational and financial history (Section 6), since a
            society has its own legitimate need to keep that history, and the payment audit trail specifically
            is never altered.
          </p>
          <p className="mt-2">
            It takes effect in two steps. Immediately: every property link you hold is ended, every role you
            hold is revoked, and you are signed out of every device and can no longer log back in. Then, your
            name, mobile number, email and profile photo are kept on record, unchanged, for{" "}
            <strong>120 days</strong> from your deletion request — matching the record-keeping period your
            society follows under its governing Co-operative Societies Act (or equivalent) and its own
            bye-laws. Once those 120 days pass, your name, mobile number and email are replaced with anonymous
            placeholders and your profile photo is deleted, so your past records no longer show who they belong
            to. If you're currently an Admin or Sub-admin, you need to step down from that role first.
          </p>
          <p className="mt-2">
            You don't need the app installed, or to already be logged in, to request this — the form below
            works from any browser, after confirming it's you with the same mobile OTP the app itself uses.
          </p>
        </Section>

        <Section title="9. Grievance Officer">
          <p>
            <span className="italic">
              [Operator to fill in: Grievance Officer's name, designation, email, and postal address, as
              required under the DPDP Act, 2023.]
            </span>
          </p>
        </Section>

        <Section title="10. Changes to this policy">
          <p>
            If this policy changes in a way that affects what data is collected or how it's used, users will be
            notified in-app (e.g. via a society notice) before the change takes effect.
          </p>
        </Section>

        <div id="delete-account" className="scroll-mt-4">
          <DeleteAccountSection />
        </div>

        <div className="text-center pt-2">
          <Link to={isAuthenticated ? "/profile" : "/login"} className="text-sm text-navy-muted underline">
            {isAuthenticated ? "Back to profile" : "Back to login"}
          </Link>
        </div>
      </div>
    </div>
  );
}

const MOBILE_RE = /^\d{10}$/;
const OTP_RE = /^\d{6}$/;

type DeleteStep = "mobile" | "otp" | "choose-account" | "confirm" | "done";

/**
 * The actual deletion flow — placed here (bottom of the Privacy Policy,
 * not the Profile page) per the user's request, and reachable without the
 * app installed or already being logged in, which also satisfies Google
 * Play's account-deletion policy requirement for a web resource.
 *
 * Reuses the same OTP login + DELETE /users/me the app itself uses — that's
 * the only way to prove the requester actually owns the account — but
 * deliberately keeps the access token in local state only, via a bare
 * axios call rather than the shared apiClient (whose interceptor reads
 * tokenStorage), so visiting this section never logs the browser into the
 * real app session.
 */
function DeleteAccountSection() {
  const [step, setStep] = useState<DeleteStep>("mobile");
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
        setWallet(null); // non-fatal — the balance note is just a courtesy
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
      } else if (data.pending) {
        setError("This Manager account needs your Admin to allow this phone first — log in once from the app, then come back here.");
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
      if (isPending(data)) {
        setError("This Manager account needs your Admin to allow this phone first — log in once from the app, then come back here.");
        return;
      }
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
    // Final gate, on top of the confirm screen itself — this is
    // irreversible, so a deliberate "are you sure" beats a single click.
    if (!window.confirm("This permanently deletes your account and can't be undone. Continue?")) return;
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
    <div className="rounded border border-danger/30 bg-danger/5 p-5 space-y-4">
      <h2 className="text-sm font-medium text-danger">Request Account Deletion</h2>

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
          />
          {error && <p className="text-sm text-danger">{error}</p>}
          <Button loading={loading} disabled={!MOBILE_RE.test(mobile)} onClick={handleRequestOtp}>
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
          />
          {error && <p className="text-sm text-danger">{error}</p>}
          <Button loading={loading} disabled={!OTP_RE.test(otp)} onClick={handleVerifyOtp}>
            Verify
          </Button>
          <button className="block text-sm text-navy-muted underline" onClick={() => setStep("mobile")}>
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
              className="w-full text-left px-4 py-3 border border-line rounded bg-white hover:border-navy transition-colors"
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
                permanently removed.
              </p>
              <p className="text-sm text-navy-muted bg-white border border-line rounded px-3 py-2">
                Having a problem with the app instead of wanting to leave? Contact our support team at{" "}
                <span className="italic">
                  [Operator to fill in: support email/phone]
                </span>{" "}
                before deleting — we may be able to help without losing your account.
              </p>
              {error && <p className="text-sm text-danger">{error}</p>}
              <Button variant="danger" loading={loading} onClick={handleDelete}>
                Delete this account
              </Button>
            </>
          )}
        </div>
      )}

      {step === "done" && (
        <p className="text-sm text-ink">Done — this account has been deleted and signed out everywhere.</p>
      )}
    </div>
  );
}

function errorMessage(e: unknown, fallback: string): string {
  const detail = (e as { response?: { data?: { detail?: string } } })?.response?.data?.detail;
  return typeof detail === "string" ? detail : fallback;
}

function Section({ title, children }: { title: string; children: ReactNode }) {
  return (
    <div className="rounded border border-line bg-white p-5 space-y-2 text-sm text-ink leading-relaxed">
      <h2 className="font-medium text-navy">{title}</h2>
      {children}
    </div>
  );
}

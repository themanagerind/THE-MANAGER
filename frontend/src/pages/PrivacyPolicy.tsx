import type { ReactNode } from "react";
import { Link } from "react-router-dom";
import { useAuth } from "@/auth/AuthContext";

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
              <strong>Profile photo:</strong> optional, for Residents/Admins/Sub-admins.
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
              <strong>Erasure ("right to be forgotten"):</strong> delete your account from your Profile page at
              any time (Section 8).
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
            Deleting your account (Profile → Delete account) is never a hard delete of the society's records —
            your past complaints, payments and visitor logs stay as part of the society's operational and
            financial history (Section 6), since a society has its own legitimate need to keep that history, and
            the payment audit trail specifically is never altered.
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
            You don't need the app installed to request this —{" "}
            <Link to="/delete-account" className="text-navy underline">this web page</Link> lets you request
            deletion from any browser, after confirming it's you with the same mobile OTP the app itself uses.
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

        <div className="text-center pt-2">
          <Link to={isAuthenticated ? "/profile" : "/login"} className="text-sm text-navy-muted underline">
            {isAuthenticated ? "Back to profile" : "Back to login"}
          </Link>
        </div>
      </div>
    </div>
  );
}

function Section({ title, children }: { title: string; children: ReactNode }) {
  return (
    <div className="rounded border border-line bg-white p-5 space-y-2 text-sm text-ink leading-relaxed">
      <h2 className="font-medium text-navy">{title}</h2>
      {children}
    </div>
  );
}

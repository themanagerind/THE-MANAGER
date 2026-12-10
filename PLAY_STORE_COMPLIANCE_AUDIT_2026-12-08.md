# Google Play Store Compliance Audit — 2026-12-08

## Scope & method

A policy-compliance review of THE-MANAGER against Google Play's
[Developer Program Policies](https://play.google.com/about/developer-content-policy/),
done ahead of the planned Android release (the app ships as a
[Trusted Web Activity](https://developer.chrome.com/docs/android/trusted-web-activity/) —
see `android/README.md` — wrapping the existing PWA). Checked: Privacy Policy
and Data Safety requirements, the account-deletion policy, permissions usage
(camera/location/microphone/notifications), payments and financial-services
policy, restricted-permissions (SMS/Call Log), user data handling, and
branding/metadata consistency. Each finding below is backed by the actual
code, not a guess — file references are given throughout.

This is **not** a substitute for Google's own Play Console pre-launch report
and policy review, which run automated and human checks this repo can't
simulate. Treat it as a punch list to clear before first submission.

---

## ✅ Already compliant

1. **Privacy Policy** (`frontend/src/pages/PrivacyPolicy.tsx`) exists, is
   reachable without login, and accurately describes what this specific
   codebase collects (checked against `identity.py`, `operations.py`,
   `payments.py`, `notifications.py`, `showcase_prefill.py` — not generic
   boilerplate). **Action still needed:** once deployed, its live URL
   (`https://<domain>/privacy-policy`) goes in the Play Console Data Safety
   form's Privacy Policy field.

2. **Account deletion policy** (Google's
   [account-deletion requirements](https://support.google.com/googleplay/android-developer/answer/13327111),
   effective 2023/2024) — satisfied on both required fronts:
   - *Web-reachable, no app install needed:* `/privacy-policy#delete-account`
     works for an anonymous visitor (verified live — mobile → OTP → confirm →
     `DELETE /users/me`, no login required).
   - *In-app:* the same page is reachable from inside the app too (Profile →
     Privacy Policy), so one implementation satisfies both halves of the
     policy rather than needing two.
   - Deletion actually erases data (not just deactivates) — `UserStatus.
     INACTIVE` + a 120-day retention window before the real anonymization
     (`user_service.delete_own_account` / `purge_overdue_deleted_accounts`),
     which Google's policy explicitly allows ("legal/security retention" is
     a named exception) as long as it's disclosed — it is, in Privacy Policy
     Section 8.

3. **No restricted SMS/Call Log permissions.** Login is mobile+OTP, but the
   OTP is entered manually (or via the OS's generic `autocomplete="one-time-
   code"` SMS hint, not a `READ_SMS`/`RECEIVE_SMS` permission) — confirmed by
   grepping the whole frontend for any native SMS auto-read code; none
   exists (an earlier WebOTP API experiment was built and then explicitly
   reverted this session, before any permission was requested). Google Play
   restricts `READ_SMS`/`RECEIVE_SMS` to default SMS/Assistant apps only —
   this app never needs to apply for that exception.

4. **No background location.** Every `navigator.geolocation` call in the
   frontend (`visitors.ts`, `platform/Societies.tsx`,
   `usePermissionsOnboarding.ts`) uses one-shot `getCurrentPosition`, never
   `watchPosition` — location is only ever read at the moment of a
   foreground, user-initiated action (Guard logging a visitor, Platform
   Owner pinning a society's GPS). Google's strict Background Location
   policy (separate declaration form, prominent in-flow disclosure) doesn't
   apply here.

5. **No government ID / sensitive-ID collection** — grepped the whole
   backend for Aadhaar/PAN/passport-style fields; none exist. One less
   "Personal and Sensitive Information" disclosure surface.

6. **Payments never move money inside the app.** `PaymentMethod` is
   `MANUAL_UPI` / `MANUAL_CASH` (resident pays outside the app, uploads a
   screenshot/receipt as proof, Admin manually approves) — Google Play
   Billing's mandate only applies to "payments for digital goods/services
   consumed in-app," and a housing society's own real-world maintenance
   dues are the standard "physical goods or real-world services" exemption
   (the same model as NoBrokerHood/MyGate/ADDA on the Play Store today). See
   the one exception under **Critical** below, though.

7. **Wallet credit isn't a purchasable virtual currency.** It's only ever
   credited from a maintenance overpayment or an Admin correction
   (`wallet_service.credit_maintenance_payment` / `apply_adjustment`), never
   bought with a separate in-app purchase flow — so it doesn't trigger Play
   Billing's virtual-currency rules either.

8. **TWA's own Android permission footprint is minimal.** No native
   AndroidManifest exists yet (per `android/README.md`, build is pending a
   live production domain), but a Bubblewrap-generated TWA doesn't declare
   `CAMERA`/`ACCESS_FINE_LOCATION`/`RECORD_AUDIO` itself — Chrome (which
   renders the TWA) holds those OS-level permissions and brokers the web
   page's `getUserMedia`/`geolocation` requests through its own permission
   UI, the same as any website. Keeps the Play Store listing's declared
   permissions list short.

9. **Sensitive permissions have a prominent, purpose-explained disclosure
   before the OS prompt** — `usePermissionsOnboarding.ts` shows an
   "Enable a few features" screen explaining *why* each of
   Notifications/Camera/Location/Microphone is wanted, before ever
   triggering the actual browser permission dialog, and is skippable. This
   is exactly the "prominent disclosure" pattern Google's Permissions
   policy asks for.

10. **App icons are real, finished assets** (`frontend/public/icons/*.png`,
    `apple-touch-icon.png`, etc. — all non-trivial file sizes, not
    placeholders), and the PWA manifest (`vite.config.ts`) and the prepared
    TWA config (`android/twa-manifest.json`) already agree on name/theme
    color/icons, so the Play Store listing and the installed app won't look
    like two different products.

---

## 🔴 Critical — fix before any production/Play Store release

**"Online" payment doesn't collect real money and auto-approves itself.**
`backend/app/services/payment_service/submission.py` marks a
`PaymentMethod.MOCK_ONLINE` payment `PAID` immediately, skipping
`PENDING_APPROVAL` entirely (unlike `MANUAL_UPI`/`MANUAL_CASH`, which need an
Admin to approve a proof). In the frontend
(`frontend/src/pages/resident/Dues.tsx`), this is the option literally
labeled **"Online"** in the payment method picker — nothing in the UI tells
a Resident it's a mock. As this stands today, any Resident who picks
"Online" gets their maintenance due marked fully paid, with **zero money
actually collected and zero verification** — a straight path to unlimited
free "payments."

This isn't just a business/financial-integrity bug (though it is a severe
one) — shipping it under a label that implies real payment processing is
also a **Deceptive Behavior** risk under Google Play policy (an app
behaving differently from what it presents to the user). Before this goes
anywhere near production or a Play Store build:
- Wire "Online" to a real payment gateway (Razorpay/PayU/Cashfree are the
  common India-first options with UPI support), with the `PAID` transition
  happening only after the gateway confirms the transaction, same
  `PENDING_APPROVAL` discipline as the manual methods — or
- Remove/hide the "Online" option entirely until that integration exists,
  leaving Manual UPI/Cash as the only live methods.

---

## ⚠️ Needs action before submission (not a code change)

1. **Finish the TWA build** — `android/README.md` is accurate and
   ready-to-follow, but every step is blocked on a live production HTTPS
   domain (steps 1–6: `bubblewrap init` against the real manifest, build the
   signing keystore, publish the real `sha256_cert_fingerprints` into
   `frontend/public/.well-known/assetlinks.json`, verify it's served, then
   upload the `.aab`).

2. **Fill in the Data Safety form accurately** in Play Console, matching
   what Section 3 of the Privacy Policy already states. Suggested mapping:

   | Data type | Collected? | Shared? | Purpose |
   |---|---|---|---|
   | Name | Yes | No | Account management |
   | Phone number | Yes | No | Account management (login identity) |
   | Email address | Yes (optional) | No | Account management |
   | Physical address | Yes (property/society address) | No | App functionality |
   | Photos (visitor entry, profile) | Yes | No | App functionality |
   | Precise location | Yes (Guard/Platform Owner, foreground only) | No | App functionality |
   | Payment info (UPI/cash proof) | Yes (as uploaded proof, not card/bank numbers) | No | App functionality |
   | App activity (complaints, bookings, votes) | Yes | No | App functionality |

   One row needs "Shared: Yes" — **Name, phone, email, address** are shared
   with Showcase (the external store) when a Resident uses "Shop Now"
   (`showcase_prefill_service.py`), user-initiated only. Declare this
   exception explicitly; it's already disclosed in Privacy Policy Section 5.

   Also answer **"Does your app allow users to request data deletion?"
   → Yes**, with the `/privacy-policy#delete-account` URL.

3. **Content rating questionnaire (IARC)** — nothing in this app is rated
   content (no UGC moderation risk beyond a closed, permissioned society's
   own complaints/notices/proposals), should land as the lowest rating tier
   with standard defaults.

4. **Target API level** — Bubblewrap's generated Gradle project defaults to
   a current `targetSdkVersion` at build time; just confirm it's not an
   older cached Bubblewrap CLI version when step 1 above actually runs
   (Play Console will reject an upload below the current minimum target
   API regardless).

---

## 💡 Advisory (non-blocking, worth doing)

1. **Location permission is requested from every role on first login**
   (`usePermissionsOnboarding.ts`), even though only the Guard and Platform
   Owner roles ever actually use it — a Resident or Manager is asked for a
   permission their account never needs. Not a Play Store policy violation
   (this is a web/Chrome permission, not a declared Android manifest
   permission), but worth scoping to the roles that need it, both for data
   minimization (DPDP Act Section 4) and to avoid an unnecessary prompt.

2. **Branding name drifts across surfaces** — in-app shows "THE MANAGER"
   (`Login.tsx`/`About.tsx`), but the PWA manifest's installed-app name is
   "Housing Society Manager" with launcher short name "Society"
   (`vite.config.ts`, `android/twa-manifest.json`). Not a policy breach, but
   worth deciding one canonical name before the Play Store listing locks it
   in (the Store listing title doesn't have to match the in-app wordmark
   exactly, but a closer match avoids user confusion/support questions).

3. **No Terms of Service / EULA page yet.** Not required by Play Store
   policy for an app like this (no subscriptions), but a housing society
   app that handles payments and resident data is the kind of product that
   usually has one for liability/dispute-resolution reasons independent of
   Play Store — worth asking the operator's own counsel whether they want
   one alongside the Privacy Policy.

4. **Voice input isn't mentioned in the Privacy Policy.** `useSpeechToText`
   uses the browser's built-in Web Speech API (Chrome sends the audio to
   Google's own speech-recognition servers to transcribe — this app's own
   backend never sees or stores raw audio, only the resulting text). Minor,
   but a one-line mention ("voice input uses your browser's built-in speech
   recognition") would make Section 3 fully exhaustive.

---

## Bottom line

Nothing here blocks *starting* the TWA build process — the Privacy Policy,
account-deletion flow, and permission handling are all already in good
shape. The one must-fix-first item is the **critical** one: "Online"
payments need a real gateway (or to be hidden) before this app collects
real residents' real maintenance dues in production, Play Store or not.

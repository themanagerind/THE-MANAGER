import { useEffect, useRef, useState, type ChangeEvent } from "react";
import { Link, useNavigate } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useAuth } from "@/auth/AuthContext";
import { usersApi } from "@/api/users";
import { residentsApi } from "@/api/residents";
import { propertiesApi, type PropertyOut, type PropertyResidentLink } from "@/api/properties";
import { notificationsApi } from "@/api/notifications";
import { paymentsApi } from "@/api/payments";
import { subscribeToPush } from "@/push/subscribe";
import { Loader, ErrorState, apiErrorMessage } from "@/components/States";
import { Badge } from "@/components/Badge";
import { Button } from "@/components/Button";
import { Input } from "@/components/Input";
import { Modal } from "@/components/Modal";
import { AuthenticatedImage } from "@/components/AuthenticatedImage";
import type { RelationshipType } from "@/types/enums";

/** Same roles the backend allows on POST/DELETE /users/me/avatar. */
const AVATAR_ROLES = new Set(["RESIDENT", "ADMIN", "SUB_ADMIN"]);

const roleLabels: Record<string, string> = {
  PLATFORM_OWNER: "Platform Owner",
  ADMIN: "Admin",
  SUB_ADMIN: "Sub-admin",
  MANAGER: "Manager",
  RESIDENT: "Resident",
  SECURITY_GUARD: "Security Guard",
};

/**
 * Self-service profile — same page for every role (Admin, Resident, ...):
 * name/email are editable, mobile is shown but not editable here (it's
 * the OTP login identity and is uniqueness-constrained, so changing it
 * needs its own re-verification flow, not a plain profile edit).
 */
export function Profile() {
  const queryClient = useQueryClient();
  const { activeRole } = useAuth();
  const [fullName, setFullName] = useState("");
  const [email, setEmail] = useState("");
  const [success, setSuccess] = useState(false);

  const profileQuery = useQuery({
    queryKey: ["profile", "me"],
    queryFn: () => usersApi.me().then((r) => r.data),
  });

  useEffect(() => {
    if (profileQuery.data) {
      setFullName(profileQuery.data.full_name);
      setEmail(profileQuery.data.email ?? "");
    }
  }, [profileQuery.data]);

  const update = useMutation({
    mutationFn: () => usersApi.updateProfile(fullName.trim(), email.trim() || undefined),
    onSuccess: () => {
      setSuccess(true);
      void queryClient.invalidateQueries({ queryKey: ["profile", "me"] });
    },
    onError: () => setSuccess(false),
  });

  if (profileQuery.isLoading) return <Loader />;
  if (profileQuery.isError) {
    return <ErrorState message="Couldn't load your profile." onRetry={() => profileQuery.refetch()} />;
  }
  const profile = profileQuery.data!;

  const dirty = fullName.trim() !== profile.full_name || email.trim() !== (profile.email ?? "");

  return (
    <div className="space-y-6 max-w-md">
      <h1 className="text-xl font-semibold text-navy">My Profile</h1>

      <div className="flex flex-wrap gap-1.5">
        {profile.roles.map((r) => (
          <Badge key={r}>{roleLabels[r] ?? r}</Badge>
        ))}
      </div>

      {activeRole && AVATAR_ROLES.has(activeRole) && <ProfilePhotoSection hasAvatar={profile.has_avatar} />}

      <PushNotificationsSection />

      <div className="space-y-4 rounded border border-line bg-paper p-4">
        <Input
          label="Full name"
          value={fullName}
          onChange={(e) => { setFullName(e.target.value); setSuccess(false); }}
        />
        <div>
          <label className="block text-sm text-navy-muted mb-1">Mobile number</label>
          <p className="px-3 py-2 border border-line rounded text-sm text-navy-muted bg-white">
            {profile.mobile}
          </p>
          <p className="text-xs text-navy-muted mt-1">
            Not editable here — this is your login number. Contact your Admin if it needs to change.
          </p>
        </div>
        <Input
          label="Email (optional)"
          type="email"
          value={email}
          onChange={(e) => { setEmail(e.target.value); setSuccess(false); }}
        />

        {update.isError && (
          <p className="text-sm text-danger">{apiErrorMessage(update.error, "Couldn't save your profile.")}</p>
        )}
        {success && !update.isPending && <p className="text-sm text-success">Saved.</p>}

        <div className="flex justify-end">
          <Button loading={update.isPending} disabled={!dirty || !fullName.trim()} onClick={() => update.mutate()}>
            Save changes
          </Button>
        </div>
      </div>

      {profile.roles.includes("RESIDENT") && (
        <MyPropertiesSection residentId={profile.id} canManage={activeRole === "RESIDENT"} />
      )}

      <DeleteAccountSection roles={profile.roles} />

      <p className="text-xs text-navy-muted text-center">
        <Link to="/about" className="underline">About</Link>
        {" · "}
        <Link to="/privacy-policy" className="underline">Privacy Policy</Link>
      </p>
    </div>
  );
}

/**
 * DPDP Act, 2023 (India) Right to Erasure — user-requested. Blocked
 * backend-side (409) for an Admin or Sub-admin, checked against every
 * role the account currently holds (app/api/v1/users.py delete_my_account)
 * — mirrored here so they see why instead of a raw error.
 */
function DeleteAccountSection({ roles }: { roles: string[] }) {
  const [confirming, setConfirming] = useState(false);
  const isAdmin = roles.includes("ADMIN");
  const isSubAdmin = roles.includes("SUB_ADMIN");

  return (
    <div className="space-y-3 rounded border border-danger/30 bg-danger/5 p-4">
      <h2 className="text-sm font-medium text-danger">Delete account</h2>

      {isAdmin && (
        <p className="text-sm text-navy-muted">
          You're currently the Admin of this society — resign and hand over to a successor first, then you can
          delete your account.{" "}
          <Link to="/admin/resign" className="text-navy underline">
            Resign as Admin
          </Link>
        </p>
      )}
      {!isAdmin && isSubAdmin && (
        <p className="text-sm text-navy-muted">
          You're currently a Sub-admin — ask your Admin to remove you as Sub-admin first, then you can delete
          your account.
        </p>
      )}
      {!isAdmin && !isSubAdmin && (
        <>
          <p className="text-sm text-navy-muted">
            Deletes your account under India's DPDP Act, 2023 (Right to Erasure) and can't be undone. You're
            signed out of every device immediately. Your personal details (name, mobile, email, photo) are kept
            on record for 120 days as required by the society's record-keeping rules, then permanently removed.
          </p>
          <Button variant="danger" onClick={() => setConfirming(true)}>
            Delete my account
          </Button>
        </>
      )}

      {confirming && <DeleteAccountModal roles={roles} onClose={() => setConfirming(false)} />}
    </div>
  );
}

function DeleteAccountModal({ roles, onClose }: { roles: string[]; onClose: () => void }) {
  const { onAccountDeleted } = useAuth();
  const navigate = useNavigate();
  const isResident = roles.includes("RESIDENT");

  const walletQuery = useQuery({
    queryKey: ["profile", "wallet", "me"],
    queryFn: () => paymentsApi.myWallet().then((r) => r.data),
    enabled: isResident,
  });

  const deleteAccount = useMutation({
    mutationFn: () => usersApi.deleteMyAccount(),
    onSuccess: async () => {
      await onAccountDeleted();
      navigate("/login");
    },
  });

  const balance = walletQuery.data?.balance ?? 0;

  return (
    <Modal open onClose={onClose} title="Delete your account?">
      <div className="space-y-4">
        {isResident && walletQuery.isSuccess && balance > 0 && (
          <p className="text-sm text-amber-800 bg-amber-50 border border-amber-300 rounded px-3 py-2">
            You have {balance} wallet credit point{balance !== 1 ? "s" : ""} left. Redeem it before deleting —
            once your account is deleted, this balance can no longer be redeemed.
          </p>
        )}
        <p className="text-sm text-navy-muted">
          You'll be signed out of every device immediately and won't be able to log back in. Your name, mobile
          and email stay on record for 120 days (the society's record-keeping period) and are then permanently
          removed. Your past complaints, payments and visitor records stay in the society's records throughout,
          but will no longer show your name or contact details once that period ends. This can't be undone.
        </p>
        {deleteAccount.isError && (
          <p className="text-sm text-danger">
            {apiErrorMessage(deleteAccount.error, "Couldn't delete your account.")}
          </p>
        )}
        <div className="flex gap-2 justify-end pt-2">
          <Button variant="secondary" onClick={onClose} disabled={deleteAccount.isPending}>
            Cancel
          </Button>
          <Button variant="danger" loading={deleteAccount.isPending} onClick={() => deleteAccount.mutate()}>
            Yes, delete my account
          </Button>
        </div>
      </div>
    </Modal>
  );
}

/**
 * Profile photo — Resident/Admin/Sub-admin can replace the sidebar's
 * default logo with their own photo. Backend validates it's actually a
 * JPEG/PNG (by signature) and caps size at 2 MB (see upload_service.py).
 */
function ProfilePhotoSection({ hasAvatar }: { hasAvatar: boolean }) {
  const queryClient = useQueryClient();
  const fileInputRef = useRef<HTMLInputElement>(null);
  const [error, setError] = useState<string | null>(null);

  function invalidateAfterChange() {
    void queryClient.invalidateQueries({ queryKey: ["profile", "me"] });
    // AppShell's sidebar header photo — see layouts/AppShell.tsx.
    void queryClient.invalidateQueries({ queryKey: ["appshell", "profile"] });
  }

  const upload = useMutation({
    mutationFn: (file: File) => usersApi.uploadAvatar(file),
    onSuccess: () => { setError(null); invalidateAfterChange(); },
    onError: (e) => setError(apiErrorMessage(e, "Couldn't upload your photo.")),
  });

  const remove = useMutation({
    mutationFn: () => usersApi.removeAvatar(),
    onSuccess: () => { setError(null); invalidateAfterChange(); },
    onError: (e) => setError(apiErrorMessage(e, "Couldn't remove your photo.")),
  });

  function handleFileChange(e: ChangeEvent<HTMLInputElement>) {
    const file = e.target.files?.[0];
    e.target.value = ""; // allow re-selecting the same file next time
    if (file) upload.mutate(file);
  }

  return (
    <div className="flex items-center gap-4 rounded border border-line bg-paper p-4">
      {hasAvatar ? (
        <AuthenticatedImage
          src="/users/me/avatar"
          alt="Your profile photo"
          className="w-14 h-14 rounded-full object-cover shrink-0 border border-line"
        />
      ) : (
        <div className="w-14 h-14 rounded-full bg-line/50 shrink-0 flex items-center justify-center text-xs text-navy-muted">
          No photo
        </div>
      )}
      <div className="flex-1 space-y-1.5">
        <p className="text-sm text-navy-muted">Shown in your sidebar in place of the app logo.</p>
        {error && <p className="text-xs text-danger">{error}</p>}
        <div className="flex gap-2">
          <input
            ref={fileInputRef}
            type="file"
            accept="image/jpeg,image/png"
            className="hidden"
            onChange={handleFileChange}
          />
          <Button
            variant="secondary"
            loading={upload.isPending}
            onClick={() => fileInputRef.current?.click()}
          >
            {hasAvatar ? "Change photo" : "Add photo"}
          </Button>
          {hasAvatar && (
            <Button variant="secondary" loading={remove.isPending} onClick={() => remove.mutate()}>
              Remove
            </Button>
          )}
        </div>
      </div>
    </div>
  );
}

/**
 * Audit finding: subscribeToPush() (first wired into the permissions
 * onboarding modal) had a working unsubscribe path on both the backend
 * (POST /notifications/push-subscriptions/unsubscribe) and the frontend
 * API client (notificationsApi.unsubscribePush) — but nothing in the UI
 * ever called it. Once a Resident/Guard/etc. subscribed, there was no
 * way to turn push back off short of blocking the site in browser
 * settings. Generic across every role (push_subscriptions.user_id isn't
 * Resident-only), so it lives on the shared Profile page.
 */
function PushNotificationsSection() {
  const [supported, setSupported] = useState(true);
  const [loading, setLoading] = useState(true);
  const [permission, setPermission] = useState<NotificationPermission>("default");
  const [subscribed, setSubscribed] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    const vapidKey = import.meta.env.VITE_WEB_PUSH_VAPID_PUBLIC_KEY;
    if (!vapidKey || !("Notification" in window) || !("serviceWorker" in navigator) || !("PushManager" in window)) {
      setSupported(false);
      setLoading(false);
      return;
    }
    setPermission(Notification.permission);
    void navigator.serviceWorker.ready.then(async (registration) => {
      const sub = await registration.pushManager.getSubscription();
      setSubscribed(!!sub);
      setLoading(false);
    });
  }, []);

  async function handleToggle() {
    setBusy(true);
    setError(null);
    try {
      if (subscribed) {
        const registration = await navigator.serviceWorker.ready;
        const sub = await registration.pushManager.getSubscription();
        if (sub) {
          // Capture the subscription's shape before unsubscribing —
          // the backend matches on it to mark the row revoked.
          const subscriptionJson = sub.toJSON();
          await sub.unsubscribe();
          await notificationsApi.unsubscribePush(subscriptionJson);
        }
        setSubscribed(false);
      } else {
        const ok = await subscribeToPush();
        setPermission(Notification.permission);
        setSubscribed(ok);
        if (!ok) setError("Couldn't enable push notifications on this device.");
      }
    } catch {
      setError("Something went wrong — try again.");
    } finally {
      setBusy(false);
    }
  }

  if (!supported || loading) return null;

  return (
    <div className="flex items-center justify-between gap-4 rounded border border-line bg-paper p-4">
      <div>
        <p className="text-sm font-medium text-ink">Push notifications</p>
        <p className="text-xs text-navy-muted mt-0.5">
          {permission === "denied"
            ? "Blocked in your browser's site settings — enable it there to turn this on."
            : subscribed
              ? "On for this device."
              : "Off — you'll only see notifications inside the app."}
        </p>
        {error && <p className="text-xs text-danger mt-1">{error}</p>}
      </div>
      <Button
        variant="secondary"
        loading={busy}
        disabled={permission === "denied"}
        onClick={() => void handleToggle()}
      >
        {subscribed ? "Turn off" : "Turn on"}
      </Button>
    </div>
  );
}

/**
 * Resident self-service property linking — "add" a property from the
 * Profile page instead of an Admin manually linking it. Unlike the
 * signup-time link (immediate) this goes to the Admin for approval first
 * (residentsApi.requestPropertyLink); shown for anyone who currently
 * holds a RESIDENT role, dual-role Admin+Resident included.
 *
 * Every write here (submitting a request, viewing your own requests) is
 * gated backend-side on the CALLER'S CURRENTLY ACTIVE role being
 * RESIDENT (Section 4: role checks are always against active_role, not
 * "any role you hold") — a dual-role Admin+Resident account currently
 * viewing as Admin would otherwise see this section, click "+ Add
 * property", and hit a raw 403 ("Requires one of: ['RESIDENT'], got
 * ADMIN"). `canManage` (Profile's activeRole === "RESIDENT") gates those
 * parts; viewing existing links stays available either way since that
 * GET endpoint allows Admin too.
 */
function MyPropertiesSection({ residentId, canManage }: { residentId: string; canManage: boolean }) {
  const queryClient = useQueryClient();
  const { switchRole } = useAuth();
  const [requesting, setRequesting] = useState(false);
  const [switching, setSwitching] = useState(false);

  const linksQuery = useQuery({
    queryKey: ["profile", "my-properties", residentId],
    queryFn: () => propertiesApi.myLinks(residentId).then((r) => r.data),
  });
  const propertiesQuery = useQuery({
    queryKey: ["profile", "properties"],
    queryFn: () => propertiesApi.list().then((r) => r.data),
  });
  const requestsQueryKey = ["profile", "property-link-requests"];
  const requestsQuery = useQuery({
    queryKey: requestsQueryKey,
    queryFn: () => residentsApi.myPropertyLinkRequests().then((r) => r.data),
    enabled: canManage,
  });

  async function handleSwitchToResident() {
    setSwitching(true);
    try {
      await switchRole("RESIDENT");
    } finally {
      setSwitching(false);
    }
  }

  const propertyById = new Map((propertiesQuery.data ?? []).map((p) => [p.id, p]));
  const activeLinks = (linksQuery.data ?? []).filter((l) => l.is_active);
  const pendingRequests = (requestsQuery.data ?? []).filter((r) => r.status === "PENDING");
  const pastRequests = (requestsQuery.data ?? []).filter((r) => r.status !== "PENDING");

  const requestableProperties = (propertiesQuery.data ?? []).filter(
    (p) =>
      !activeLinks.some((l) => l.property_id === p.id) &&
      !pendingRequests.some((r) => r.property_id === p.id)
  );

  return (
    <div className="space-y-4 rounded border border-line bg-paper p-4">
      <div className="flex items-center justify-between">
        <h2 className="text-sm font-medium text-navy-muted">My properties</h2>
        {canManage ? (
          <Button variant="secondary" onClick={() => setRequesting(true)}>+ Add property</Button>
        ) : (
          <Button variant="secondary" loading={switching} onClick={() => void handleSwitchToResident()}>
            Switch to Resident to add a property
          </Button>
        )}
      </div>

      {(linksQuery.isLoading || propertiesQuery.isLoading) && <Loader />}

      {!linksQuery.isLoading && activeLinks.length === 0 && (
        <p className="text-sm text-navy-muted">No properties linked yet.</p>
      )}
      {activeLinks.length > 0 && (
        <ul className="space-y-2">
          {activeLinks.map((l) => (
            <li key={l.id} className="border border-line rounded px-3 py-2 bg-white space-y-1.5">
              <div className="flex items-center justify-between text-sm text-ink">
                <span>{propertyById.get(l.property_id)?.house_number ?? "—"}</span>
                <span className="text-xs text-navy-muted">{l.relationship_type === "OWNER" ? "Owner" : "Tenant"}</span>
              </div>
              {l.relationship_type === "TENANT" && <OwnerContactRow link={l} residentId={residentId} />}
              <VisitorPreferenceRow link={l} residentId={residentId} />
            </li>
          ))}
        </ul>
      )}

      {pendingRequests.length > 0 && (
        <div>
          <p className="text-xs text-navy-muted mb-1">Awaiting your Admin's approval</p>
          <ul className="space-y-1">
            {pendingRequests.map((r) => (
              <li
                key={r.id}
                className="flex items-center justify-between text-sm text-ink border border-line rounded px-3 py-1.5 bg-white"
              >
                <span>
                  {propertyById.get(r.property_id)?.house_number ?? "—"}{" "}
                  <span className="text-xs text-navy-muted">
                    ({r.relationship_type === "OWNER" ? "Owner" : "Tenant"})
                  </span>
                </span>
                <Badge status="PENDING">Pending</Badge>
              </li>
            ))}
          </ul>
        </div>
      )}

      {pastRequests.length > 0 && (
        <div>
          <p className="text-xs text-navy-muted mb-1">Past requests</p>
          <ul className="space-y-1">
            {pastRequests.map((r) => (
              <li
                key={r.id}
                className="flex items-center justify-between text-sm text-ink border border-line rounded px-3 py-1.5 bg-white"
              >
                <span>{propertyById.get(r.property_id)?.house_number ?? "—"}</span>
                <Badge status={r.status}>{r.status === "APPROVED" ? "Approved" : "Rejected"}</Badge>
              </li>
            ))}
          </ul>
        </div>
      )}

      {requesting && (
        <RequestPropertyLinkModal
          properties={requestableProperties}
          onClose={() => setRequesting(false)}
          onSuccess={() => {
            setRequesting(false);
            void queryClient.invalidateQueries({ queryKey: requestsQueryKey });
          }}
        />
      )}
    </div>
  );
}

/**
 * Owner contact details for a Tenant's own link — a Tenant can now sign
 * up (or request a link) with no Owner account in the system at all, so
 * there's otherwise no record of who the Owner actually is. Self-filled,
 * free text, not a real account/login.
 */
function OwnerContactRow({ link, residentId }: { link: PropertyResidentLink; residentId: string }) {
  const queryClient = useQueryClient();
  const [editing, setEditing] = useState(false);
  const [name, setName] = useState(link.owner_contact_name ?? "");
  const [mobile, setMobile] = useState(link.owner_contact_mobile ?? "");

  const save = useMutation({
    mutationFn: () => residentsApi.updateOwnerContact(link.id, name.trim() || null, mobile.trim() || null),
    onSuccess: () => {
      setEditing(false);
      void queryClient.invalidateQueries({ queryKey: ["profile", "my-properties", residentId] });
    },
  });

  if (!editing) {
    return (
      <div className="flex items-center justify-between text-xs text-navy-muted pt-1 border-t border-line">
        {link.owner_contact_name || link.owner_contact_mobile ? (
          <span>
            Owner: {link.owner_contact_name || "—"}
            {link.owner_contact_mobile && ` · ${link.owner_contact_mobile}`}
          </span>
        ) : (
          <span>Owner details not added</span>
        )}
        <button className="underline shrink-0 ml-2" onClick={() => setEditing(true)}>
          {link.owner_contact_name || link.owner_contact_mobile ? "Edit" : "+ Add owner details"}
        </button>
      </div>
    );
  }

  return (
    <div className="space-y-2 pt-1 border-t border-line">
      <Input label="Owner's name" value={name} onChange={(e) => setName(e.target.value)} />
      <Input
        label="Owner's mobile (optional)"
        type="tel"
        inputMode="numeric"
        value={mobile}
        onChange={(e) => setMobile(e.target.value.replace(/\D/g, "").slice(0, 10))}
      />
      {save.isError && (
        <p className="text-xs text-danger">{apiErrorMessage(save.error, "Couldn't save owner details.")}</p>
      )}
      <div className="flex justify-end gap-2">
        <button
          className="text-xs text-navy-muted underline"
          onClick={() => {
            setEditing(false);
            setName(link.owner_contact_name ?? "");
            setMobile(link.owner_contact_mobile ?? "");
          }}
        >
          Cancel
        </button>
        <Button variant="secondary" loading={save.isPending} onClick={() => save.mutate()}>
          Save
        </Button>
      </div>
    </div>
  );
}

/**
 * User-requested: a Resident opting in, on their own Profile page, to
 * "only let in visitors I've pre-approved" for this flat. Doesn't
 * change the Guard's existing walk-in flow — every active Resident
 * still gets the same Allow/Deny push either way; this only shows the
 * Guard a warning at flat-lookup time so they confirm carefully before
 * proceeding with a non-pre-approved visitor.
 */
function VisitorPreferenceRow({ link, residentId }: { link: PropertyResidentLink; residentId: string }) {
  const queryClient = useQueryClient();
  const toggle = useMutation({
    mutationFn: () => residentsApi.updateVisitorPreference(link.id, !link.requires_pre_approved_visitors_only),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["profile", "my-properties", residentId] });
    },
  });

  return (
    <div className="space-y-1 pt-1 border-t border-line">
      <div className="flex items-center justify-between text-xs text-navy-muted">
        <span>
          {link.requires_pre_approved_visitors_only
            ? "Only visitors I've pre-approved are let in"
            : "Any walk-in visitor can be let in (after you confirm)"}
        </span>
        <button
          className="underline shrink-0 ml-2 disabled:opacity-50"
          disabled={toggle.isPending}
          onClick={() => toggle.mutate()}
        >
          {link.requires_pre_approved_visitors_only ? "Turn off" : "Turn on"}
        </button>
      </div>
      {toggle.isError && (
        <p className="text-xs text-danger">{apiErrorMessage(toggle.error, "Couldn't save this.")}</p>
      )}
    </div>
  );
}

function RequestPropertyLinkModal({
  properties, onClose, onSuccess,
}: { properties: PropertyOut[]; onClose: () => void; onSuccess: () => void }) {
  const [propertyId, setPropertyId] = useState("");
  const [relationshipType, setRelationshipType] = useState<RelationshipType>("OWNER");
  const [reason, setReason] = useState("");
  const [error, setError] = useState<string | null>(null);

  const request = useMutation({
    mutationFn: () => residentsApi.requestPropertyLink(propertyId, relationshipType, reason.trim() || undefined),
    onSuccess,
    onError: (e) => setError(apiErrorMessage(e, "Couldn't submit the request.")),
  });

  return (
    <Modal open onClose={onClose} title="Add a property">
      <div className="space-y-4">
        <p className="text-xs text-navy-muted">
          This goes to your Admin for approval — it won't take effect until they approve it.
        </p>
        {properties.length === 0 ? (
          <p className="text-sm text-navy-muted">No other properties available to request right now.</p>
        ) : (
          <div>
            <label className="block text-sm text-navy-muted mb-1">Property</label>
            <select
              value={propertyId}
              onChange={(e) => setPropertyId(e.target.value)}
              className="w-full px-3 py-2 border border-line rounded text-sm text-ink bg-white focus:border-navy"
            >
              <option value="">Select a property</option>
              {properties.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.house_number} ({p.house_type === "FLAT" ? "Flat" : "Bungalow"})
                </option>
              ))}
            </select>
          </div>
        )}
        <div>
          <label className="block text-sm text-navy-muted mb-1">Relationship</label>
          <div className="flex gap-2">
            {(["OWNER", "TENANT"] as RelationshipType[]).map((opt) => (
              <button
                key={opt}
                type="button"
                onClick={() => setRelationshipType(opt)}
                className={`px-3 py-1.5 rounded text-sm border ${
                  relationshipType === opt ? "bg-navy text-white border-navy" : "border-line text-navy-muted"
                }`}
              >
                {opt === "OWNER" ? "Owner" : "Tenant"}
              </button>
            ))}
          </div>
        </div>
        <Input
          label="Reason (optional)"
          value={reason}
          onChange={(e) => setReason(e.target.value)}
          placeholder="e.g. I bought this flat"
        />
        {error && <p className="text-sm text-danger">{error}</p>}
        <div className="flex gap-2 justify-end pt-2">
          <Button variant="secondary" onClick={onClose}>Cancel</Button>
          <Button loading={request.isPending} disabled={!propertyId} onClick={() => request.mutate()}>
            Submit
          </Button>
        </div>
      </div>
    </Modal>
  );
}

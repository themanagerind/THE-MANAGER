import { useState } from "react";
import { Link } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { paymentsApi } from "@/api/payments";
import { complaintsApi } from "@/api/complaints";
import { adminChangeApi, type PendingAdminChangeApprovalOut } from "@/api/adminChange";
import { locationsApi, propertyDeleteRequestsApi, type PropertyDeleteRequestOut } from "@/api/societies";
import { propertiesApi } from "@/api/properties";
import { subadminsApi } from "@/api/residents";
import { useAuth } from "@/auth/AuthContext";
import { Loader, apiErrorMessage } from "@/components/States";
import { Button } from "@/components/Button";
import { ManagerLoginRequests } from "@/components/ManagerLoginRequests";
import { StructureDiagram } from "@/components/StructureDiagram";

function StatCard({ label, value, to }: { label: string; value: number | string; to: string }) {
  return (
    <Link
      to={to}
      className="block border border-line rounded p-4 hover:border-navy transition-colors bg-white"
    >
      <p className="text-2xl font-semibold text-navy">{value}</p>
      <p className="text-sm text-navy-muted mt-1">{label}</p>
    </Link>
  );
}

/** Same stat-card layout as AdminOverview, scoped to what a Sub-admin
 * actually has: Dues, Complaints, Proposals, Expenses — no Residents,
 * Properties, Notices, Amenities, Visitors or Accounts (Admin-only). */
export function SubAdminOverview() {
  const queryClient = useQueryClient();
  const { userId } = useAuth();
  const pendingPayments = useQuery({
    queryKey: ["dues", "payments", "pending"],
    queryFn: () => paymentsApi.pending().then((r) => r.data),
  });
  const complaints = useQuery({
    queryKey: ["subadmin", "complaints"],
    queryFn: () => complaintsApi.list().then((r) => r.data),
  });
  const adminChangeQueryKey = ["subadmin", "admin-change-requests", "pending-for-me"];
  const adminChangeApprovals = useQuery({
    queryKey: adminChangeQueryKey,
    queryFn: () => adminChangeApi.pendingForMe().then((r) => r.data),
  });

  const decide = useMutation({
    mutationFn: ({ requestId, approve }: { requestId: string; approve: boolean }) =>
      adminChangeApi.decide(requestId, approve),
    onSuccess: () => void queryClient.invalidateQueries({ queryKey: adminChangeQueryKey }),
  });

  // User-requested: a Platform Owner deleting a Bungalow house/floor from
  // a Row this Sub-admin is scoped to needs this sign-off too, alongside
  // the society's Admin, before it's actually removed.
  const deleteRequestsQueryKey = ["subadmin", "property-delete-requests", "pending"];
  const [deleteReasonDrafts, setDeleteReasonDrafts] = useState<Record<string, string>>({});
  const deleteRequests = useQuery({
    queryKey: deleteRequestsQueryKey,
    queryFn: () => propertyDeleteRequestsApi.pendingForSubAdmin().then((r) => r.data),
  });
  const decideDelete = useMutation({
    mutationFn: ({ id, approve }: { id: string; approve: boolean }) =>
      propertyDeleteRequestsApi.decideAsSubAdmin(id, approve, deleteReasonDrafts[id]?.trim() || undefined),
    onSuccess: () => void queryClient.invalidateQueries({ queryKey: deleteRequestsQueryKey }),
  });

  const loading = pendingPayments.isLoading || complaints.isLoading;
  const openComplaints = complaints.data?.filter((c) => c.status === "OPEN").length ?? 0;

  // User-requested: a read-only structure overview, same as Resident's
  // Dashboard and Admin's Properties page — defaults to this Sub-admin's
  // own assigned Wing/Row (their scope, not a residence — a Sub-admin
  // doesn't have to actually live there) instead of showing the whole
  // society at once; falls back to the first Wing/Row if they have no
  // active scope assignment at all. A dropdown (inside StructureDiagram)
  // still lets them look at any other Wing/Row.
  const locationsQuery = useQuery({
    queryKey: ["subadmin", "locations"],
    queryFn: () => locationsApi.list().then((r) => r.data),
  });
  const propertiesQuery = useQuery({
    queryKey: ["subadmin", "properties"],
    queryFn: () => propertiesApi.list().then((r) => r.data),
  });
  const myScopesQuery = useQuery({
    queryKey: ["subadmin", "my-scopes", userId],
    queryFn: () => subadminsApi.scopes(userId!).then((r) => r.data),
    enabled: !!userId,
  });
  const myScopeLocationId =
    myScopesQuery.data?.find((s) => s.revoked_at === null)?.location_id ?? locationsQuery.data?.[0]?.id;

  return (
    <div className="space-y-6">
      <h1 className="text-xl font-semibold text-navy">Overview</h1>

      <ManagerLoginRequests />

      {adminChangeApprovals.data && adminChangeApprovals.data.length > 0 && (
        <section className="space-y-2">
          <h2 className="text-sm font-medium text-navy-muted">Admin change approvals</h2>
          <ul className="space-y-2">
            {adminChangeApprovals.data.map((a: PendingAdminChangeApprovalOut) => (
              <li key={a.approval_id} className="border border-line rounded p-4 bg-white space-y-2">
                <p className="text-sm text-ink">
                  There's a request to make <span className="font-medium">{a.new_admin_full_name}</span> (
                  {a.new_admin_mobile}) the new Admin of your society — either the Platform Owner started this, or
                  the current Admin is resigning and picked them as successor.
                </p>
                {decide.isError && decide.variables?.requestId === a.request_id && (
                  <p className="text-xs text-danger">
                    {apiErrorMessage(decide.error, "Could not record your decision.")}
                  </p>
                )}
                <div className="flex gap-2 justify-end">
                  <Button
                    variant="secondary"
                    loading={decide.isPending && decide.variables?.requestId === a.request_id && !decide.variables?.approve}
                    onClick={() => decide.mutate({ requestId: a.request_id, approve: false })}
                  >
                    Reject
                  </Button>
                  <Button
                    loading={decide.isPending && decide.variables?.requestId === a.request_id && decide.variables?.approve}
                    onClick={() => decide.mutate({ requestId: a.request_id, approve: true })}
                  >
                    Approve
                  </Button>
                </div>
              </li>
            ))}
          </ul>
        </section>
      )}

      {deleteRequests.data && deleteRequests.data.length > 0 && (
        <section className="space-y-2">
          <h2 className="text-sm font-medium text-navy-muted">House deletion approvals</h2>
          <ul className="space-y-2">
            {deleteRequests.data.map((req: PropertyDeleteRequestOut) => (
              <li key={req.id} className="border border-line rounded p-4 bg-white space-y-2">
                <p className="text-sm text-ink">
                  The Platform Owner wants to delete <span className="font-medium">{req.house_number}</span> in a
                  Row you're assigned to — it won't be removed unless you (and the Admin) approve.
                </p>
                <input
                  value={deleteReasonDrafts[req.id] ?? ""}
                  onChange={(e) => setDeleteReasonDrafts((prev) => ({ ...prev, [req.id]: e.target.value }))}
                  placeholder="Reason (optional, shown if you reject)"
                  className="w-full px-2 py-1.5 border border-line rounded text-sm text-ink bg-white focus:border-navy"
                />
                {decideDelete.isError && decideDelete.variables?.id === req.id && (
                  <p className="text-xs text-danger">
                    {apiErrorMessage(decideDelete.error, "Could not record your decision.")}
                  </p>
                )}
                <div className="flex gap-2 justify-end">
                  <Button
                    variant="secondary"
                    loading={decideDelete.isPending && decideDelete.variables?.id === req.id && !decideDelete.variables?.approve}
                    onClick={() => decideDelete.mutate({ id: req.id, approve: false })}
                  >
                    Reject
                  </Button>
                  <Button
                    loading={decideDelete.isPending && decideDelete.variables?.id === req.id && decideDelete.variables?.approve}
                    onClick={() => decideDelete.mutate({ id: req.id, approve: true })}
                  >
                    Approve
                  </Button>
                </div>
              </li>
            ))}
          </ul>
        </section>
      )}

      {loading ? (
        <Loader />
      ) : (
        <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
          <StatCard label="Payments awaiting approval" value={pendingPayments.data?.length ?? 0} to="/subadmin/dues" />
          <StatCard label="Open complaints" value={openComplaints} to="/subadmin/complaints" />
          <StatCard label="Proposals" value="→" to="/subadmin/proposals" />
          <StatCard label="Expense bills" value="→" to="/subadmin/expense-bills" />
        </div>
      )}

      {locationsQuery.data && propertiesQuery.data && (
        <section className="space-y-2">
          <h2 className="text-sm font-medium text-navy-muted">Society structure</h2>
          <div className="border border-line rounded p-4 bg-white">
            <StructureDiagram
              locations={locationsQuery.data}
              properties={propertiesQuery.data}
              defaultLocationId={myScopeLocationId}
            />
          </div>
        </section>
      )}

      <ResignAsSubAdmin />
    </div>
  );
}

/** The Sub-admin stepping down themselves — the Admin approves it (which
 * removes the Sub-admin role and every Wing/Row) or rejects it. */
function ResignAsSubAdmin() {
  const queryClient = useQueryClient();
  const [open, setOpen] = useState(false);
  const [reason, setReason] = useState("");
  const [error, setError] = useState<string | null>(null);
  const queryKey = ["subadmin", "resignations", "mine"];
  const mine = useQuery({ queryKey, queryFn: () => subadminsApi.myResignations().then((r) => r.data) });
  const latest = mine.data?.[0];

  const submit = useMutation({
    mutationFn: () => subadminsApi.submitResignation(reason.trim() || undefined),
    onSuccess: () => {
      setOpen(false);
      setReason("");
      setError(null);
      void queryClient.invalidateQueries({ queryKey });
    },
    onError: (e) => setError(apiErrorMessage(e, "Couldn't send your resignation.")),
  });

  if (!mine.data) return null;

  return (
    <section className="space-y-2 border border-line rounded p-3 bg-paper max-w-xl">
      <h2 className="text-sm font-medium text-navy-muted">Step down as Sub-admin</h2>
      {latest?.status === "PENDING" ? (
        <p className="text-sm text-ink">
          Your resignation was sent on {new Date(latest.created_at).toLocaleDateString("en-IN")} and is waiting for
          the Admin&apos;s approval.
        </p>
      ) : (
        <>
          {latest?.status === "REJECTED" && (
            <p className="text-xs text-navy-muted">
              The Admin didn&apos;t accept your last resignation{latest.decision_reason ? `: ${latest.decision_reason}` : "."}
            </p>
          )}
          {!open ? (
            <Button variant="danger" onClick={() => setOpen(true)}>Resign as Sub-admin</Button>
          ) : (
            <div className="space-y-2">
              <input
                value={reason}
                onChange={(e) => setReason(e.target.value)}
                placeholder="Reason (optional)"
                className="w-full px-3 py-2 border border-line rounded text-sm text-ink bg-white focus:border-navy"
              />
              <p className="text-xs text-navy-muted">
                Once the Admin approves, you stop being Sub-admin of all your Wings/Rows. You stay a Resident.
              </p>
              <div className="flex gap-2">
                <Button variant="danger" loading={submit.isPending} onClick={() => submit.mutate()}>
                  Send resignation
                </Button>
                <Button variant="secondary" onClick={() => setOpen(false)}>Cancel</Button>
              </div>
            </div>
          )}
        </>
      )}
      {error && <p className="text-sm text-danger">{error}</p>}
    </section>
  );
}

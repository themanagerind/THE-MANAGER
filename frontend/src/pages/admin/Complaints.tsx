import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { complaintsApi, complaintPlace, type ComplaintOut } from "@/api/complaints";
import { Loader, EmptyState, ErrorState, apiErrorMessage } from "@/components/States";
import { Badge } from "@/components/Badge";
import { Table } from "@/components/Table";
import { Button } from "@/components/Button";
import { Modal } from "@/components/Modal";
import { staffApi } from "@/api/staff";
import type { ComplaintStatus } from "@/types/enums";

/** Natural workflow order for the UI's action button — the backend
 * doesn't enforce a state machine on complaint status (see
 * pages/manager/Complaints.tsx), this only shapes what's offered next. */
const nextStatus: Partial<Record<ComplaintStatus, ComplaintStatus>> = {
  OPEN: "IN_PROGRESS",
  IN_PROGRESS: "RESOLVED",
  RESOLVED: "CLOSED",
};
const nextActionLabel: Partial<Record<ComplaintStatus, string>> = {
  OPEN: "Start",
  IN_PROGRESS: "Mark resolved",
  RESOLVED: "Close",
};

export function AdminComplaints() {
  const queryClient = useQueryClient();
  const [assigning, setAssigning] = useState<ComplaintOut | null>(null);

  const complaintsQuery = useQuery({
    queryKey: ["admin", "complaints"],
    queryFn: () => complaintsApi.list().then((r) => r.data),
  });

  const advance = useMutation({
    mutationFn: ({ id, status }: { id: string; status: ComplaintStatus }) => complaintsApi.updateStatus(id, status),
    onSuccess: () => void queryClient.invalidateQueries({ queryKey: ["admin", "complaints"] }),
  });

  return (
    <div className="space-y-4">
      <h1 className="text-xl font-semibold text-navy">Complaints</h1>

      {complaintsQuery.isLoading && <Loader />}
      {complaintsQuery.isError && (
        <ErrorState message="Couldn't load complaints." onRetry={() => complaintsQuery.refetch()} />
      )}
      {complaintsQuery.data && complaintsQuery.data.length === 0 && (
        <EmptyState title="No complaints" description="Complaints raised by Residents will show up here." />
      )}
      {complaintsQuery.data && complaintsQuery.data.length > 0 && (
        <Table<ComplaintOut>
          keyFor={(c) => c.id}
          columns={[
            {
              header: "Complaint",
              render: (c) => (
                <div className="max-w-xs">
                  <p className="font-medium">{c.title}</p>
                  <p className="text-xs text-navy-muted whitespace-pre-wrap">{c.description}</p>
                </div>
              ),
            },
            {
              header: "House",
              render: (c) => (
                <div>
                  <p className="font-medium">{complaintPlace(c)}</p>
                  {c.resident_name && <p className="text-xs text-navy-muted">{c.resident_name}</p>}
                </div>
              ),
            },
            { header: "Category", render: (c) => c.category },
            { header: "Status", render: (c) => <Badge status={c.status}>{c.status.replace("_", " ")}</Badge> },
            { header: "Raised", render: (c) => new Date(c.created_at).toLocaleDateString("en-IN") },
            {
              header: "",
              render: (c) => {
                const target = nextStatus[c.status];
                const label = nextActionLabel[c.status];
                return (
                  <div className="flex gap-2 justify-end">
                    <Button variant="secondary" onClick={() => setAssigning(c)}>Assign</Button>
                    {target && label && (
                      <Button
                        variant="secondary"
                        loading={advance.isPending && advance.variables?.id === c.id}
                        onClick={() => advance.mutate({ id: c.id, status: target })}
                      >
                        {label}
                      </Button>
                    )}
                  </div>
                );
              },
            },
          ]}
          rows={complaintsQuery.data}
        />
      )}

      {assigning && (
        <AssignModal
          complaint={assigning}
          onClose={() => setAssigning(null)}
          onSuccess={() => setAssigning(null)}
        />
      )}
    </div>
  );
}

function AssignModal({
  complaint, onClose, onSuccess,
}: { complaint: ComplaintOut; onClose: () => void; onSuccess: () => void }) {
  const queryClient = useQueryClient();
  const [managerId, setManagerId] = useState("");
  const [error, setError] = useState<string | null>(null);

  // User-requested: Admin picks the Manager by name instead of pasting a
  // user ID they had no way to find.
  const staffQuery = useQuery({
    queryKey: ["admin", "staff"],
    queryFn: () => staffApi.list().then((r) => r.data),
  });
  const managers = (staffQuery.data ?? []).filter((s) => s.role === "MANAGER" && s.status === "ACTIVE");
  const selectedId = managerId || (managers.length === 1 ? managers[0].id : "");

  const assign = useMutation({
    mutationFn: () => complaintsApi.assign(complaint.id, selectedId),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["admin", "complaints"] });
      onSuccess();
    },
    onError: (e) => setError(apiErrorMessage(e, "Couldn't assign this complaint.")),
  });

  return (
    <Modal open onClose={onClose} title={`Assign — ${complaint.title}`}>
      <div className="space-y-4">
        {staffQuery.isLoading && <Loader />}
        {staffQuery.isError && <ErrorState message="Couldn't load your Managers." onRetry={() => staffQuery.refetch()} />}
        {staffQuery.data && managers.length === 0 && (
          <p className="text-sm text-danger">No active Manager yet — add one on the Staff page first.</p>
        )}
        {managers.length > 0 && (
          <div>
            <label htmlFor="assign-manager" className="block text-sm text-navy-muted mb-1">Manager</label>
            <select
              id="assign-manager"
              value={selectedId}
              onChange={(e) => setManagerId(e.target.value)}
              className="w-full px-3 py-2 border border-line rounded text-sm text-ink bg-white focus:border-navy"
            >
              <option value="" disabled>Select a Manager</option>
              {managers.map((m) => (
                <option key={m.id} value={m.id}>{m.full_name} · {m.mobile}</option>
              ))}
            </select>
          </div>
        )}
        {error && <p className="text-sm text-danger">{error}</p>}
        <div className="flex gap-2 justify-end pt-2">
          <Button variant="secondary" onClick={onClose}>Cancel</Button>
          <Button loading={assign.isPending} disabled={!selectedId} onClick={() => assign.mutate()}>
            Assign
          </Button>
        </div>
      </div>
    </Modal>
  );
}

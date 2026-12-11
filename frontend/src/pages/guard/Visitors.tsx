import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { visitorsApi, WALK_IN_STATUS_LABEL, type GuardVisitorOut, type WalkInRequestOut } from "@/api/visitors";
import { Loader, EmptyState, ErrorState, apiErrorMessage } from "@/components/States";
import { Badge } from "@/components/Badge";
import { Table } from "@/components/Table";
import { Button } from "@/components/Button";
import { WalkInVisitorModal } from "@/components/WalkInVisitorModal";
import { MarkEntryModal } from "@/components/MarkEntryModal";
import { AuthenticatedImage } from "@/components/AuthenticatedImage";
import type { WalkInRequestStatus } from "@/types/enums";

const QUERY_KEY = ["guard", "visitors"];
const HISTORY_KEY = ["walk-ins", "history"];

/** Badge colour for each walk-in outcome (reuses Badge's status tones). */
const WALK_IN_TONE: Record<WalkInRequestStatus, string> = {
  PENDING: "PENDING",
  ALLOWED: "APPROVED",
  DENIED: "REJECTED",
  EXPIRED: "CANCELLED",
};

/** Every walk-in at this gate with its outcome — user-requested: only
 * allowed walk-ins become Visitors (the table above), so denied and
 * unanswered ones used to leave no record once the walk-in popup closed.
 * Refreshes every 5s while one is still waiting, else every 30s. */
function WalkInHistory() {
  const [limit, setLimit] = useState(20);
  const historyQuery = useQuery({
    queryKey: [...HISTORY_KEY, limit],
    queryFn: () => visitorsApi.walkInHistory(0, limit).then((r) => r.data),
    refetchInterval: (query) =>
      query.state.data?.items.some((w) => w.status === "PENDING") ? 5_000 : 30_000,
  });
  const page = historyQuery.data;

  return (
    <section className="space-y-2">
      <h2 className="text-lg font-semibold text-navy">Walk-in history</h2>
      {historyQuery.isLoading && <Loader />}
      {historyQuery.isError && (
        <ErrorState message="Couldn't load walk-in history." onRetry={() => historyQuery.refetch()} />
      )}
      {page && page.items.length === 0 && (
        <EmptyState title="No walk-ins yet" description="Every walk-in visitor you log shows up here with its outcome." />
      )}
      {page && page.items.length > 0 && (
        <Table<WalkInRequestOut>
          keyFor={(w) => w.id}
          columns={[
            { header: "House", render: (w) => <span className="font-medium">{w.property_house_number}</span> },
            { header: "Visitor", render: (w) => w.visitor_name },
            {
              header: "Status",
              render: (w) => <Badge status={WALK_IN_TONE[w.status]}>{WALK_IN_STATUS_LABEL[w.status]}</Badge>,
            },
            {
              header: "Time",
              render: (w) =>
                new Date(w.created_at).toLocaleString("en-IN", {
                  day: "numeric", month: "short", hour: "2-digit", minute: "2-digit",
                }),
            },
            { header: "Mobile", render: (w) => w.visitor_mobile ?? "—" },
            {
              header: "Photo",
              render: (w) =>
                w.has_photo ? (
                  <AuthenticatedImage
                    src={visitorsApi.walkInPhotoUrl(w.id)}
                    alt={w.visitor_name}
                    className="w-10 h-10 rounded object-cover border border-line"
                    fallback={<span>—</span>}
                  />
                ) : (
                  "—"
                ),
            },
          ]}
          rows={page.items}
        />
      )}
      {page && page.total > page.items.length && limit < 100 && (
        <Button variant="secondary" onClick={() => setLimit((l) => Math.min(l + 20, 100))}>Show more</Button>
      )}
    </section>
  );
}

/** Security Guard's gate view — Section 21 data boundary: only what's
 * needed to let someone in/out (house number, visitor name/mobile, visit
 * date, status), never resident/payment/wallet data. Entry/exit
 * eligibility reads currently_inside (not status alone) because an
 * ALL_TIME (recurring) visitor's status never leaves PRE_APPROVED/
 * EXPECTED — the backend enforces the real rule (409 otherwise); these
 * just hide a button once it's no longer valid. */
export function GuardVisitors() {
  const queryClient = useQueryClient();
  const [actionError, setActionError] = useState<string | null>(null);
  const [walkInOpen, setWalkInOpen] = useState(false);
  const [entryTarget, setEntryTarget] = useState<GuardVisitorOut | null>(null);

  const visitorsQuery = useQuery({
    queryKey: QUERY_KEY,
    queryFn: () => visitorsApi.guardView().then((r) => r.data),
  });

  const markExit = useMutation({
    mutationFn: (id: string) => visitorsApi.markExit(id),
    onSuccess: () => {
      setActionError(null);
      void queryClient.invalidateQueries({ queryKey: QUERY_KEY });
    },
    onError: (e) => setActionError(apiErrorMessage(e, "Couldn't mark exit.")),
  });

  const sorted = [...(visitorsQuery.data ?? [])].sort(
    (a, b) => new Date(b.visit_date).getTime() - new Date(a.visit_date).getTime()
  );

  return (
    <div className="space-y-4">
      <div className="flex items-center justify-between">
        <h1 className="text-xl font-semibold text-navy">Visitors</h1>
        <Button onClick={() => setWalkInOpen(true)}>Walk-in visitor</Button>
      </div>

      <WalkInVisitorModal
        open={walkInOpen}
        onClose={() => {
          setWalkInOpen(false);
          void queryClient.invalidateQueries({ queryKey: QUERY_KEY });
          void queryClient.invalidateQueries({ queryKey: HISTORY_KEY });
        }}
      />

      <MarkEntryModal
        visitor={entryTarget}
        onClose={() => setEntryTarget(null)}
        onSuccess={() => {
          setActionError(null);
          void queryClient.invalidateQueries({ queryKey: QUERY_KEY });
        }}
      />

      {visitorsQuery.isLoading && <Loader />}
      {visitorsQuery.isError && (
        <ErrorState message="Couldn't load visitors." onRetry={() => visitorsQuery.refetch()} />
      )}
      {visitorsQuery.data && visitorsQuery.data.length === 0 && (
        <EmptyState title="No visitors yet" description="Resident pre-approvals show up here for entry/exit." />
      )}
      {actionError && <p className="text-sm text-danger">{actionError}</p>}
      {visitorsQuery.data && visitorsQuery.data.length > 0 && (
        <Table<GuardVisitorOut>
          keyFor={(v) => v.id}
          columns={[
            { header: "House", render: (v) => <span className="font-medium">{v.property_house_number}</span> },
            { header: "Visitor", render: (v) => v.visitor_name },
            { header: "Mobile", render: (v) => v.visitor_mobile ?? "—" },
            { header: "Visit date", render: (v) => new Date(v.visit_date).toLocaleDateString("en-IN") },
            { header: "Logged at", render: (v) => new Date(v.created_at).toLocaleString("en-IN") },
            {
              header: "Status",
              render: (v) => (
                <div className="flex items-center gap-2">
                  <Badge status={v.status}>{v.status.replace("_", " ")}</Badge>
                  {v.approval_type === "ALL_TIME" && <Badge>Recurring</Badge>}
                </div>
              ),
            },
            {
              header: "",
              render: (v) => (
                <div className="flex justify-end">
                  {v.currently_inside ? (
                    <Button
                      variant="secondary"
                      loading={markExit.isPending && markExit.variables === v.id}
                      onClick={() => markExit.mutate(v.id)}
                    >
                      Mark exit
                    </Button>
                  ) : (
                    (v.status === "PRE_APPROVED" || v.status === "EXPECTED") && (
                      <Button onClick={() => setEntryTarget(v)}>Mark entry</Button>
                    )
                  )}
                </div>
              ),
            },
          ]}
          rows={sorted}
        />
      )}

      <WalkInHistory />
    </div>
  );
}

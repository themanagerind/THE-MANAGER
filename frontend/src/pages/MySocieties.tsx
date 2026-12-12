import { roleNames, useMyAccounts } from "@/hooks/useMyAccounts";
import { useSocietySwitch } from "@/hooks/useSocietySwitch";
import { Loader, EmptyState, ErrorState } from "@/components/States";
import { Button } from "@/components/Button";
import type { AccountChoice } from "@/api/auth";

/** "My societies" (user-requested): one card per society account on this
 * mobile with what's waiting there, so a Manager running several
 * societies sees everything at a glance and opens one with a tap. Counts
 * are never shown for a society that hasn't allowed this phone yet. */
export function MySocieties() {
  const query = useMyAccounts();
  const { switchTo, busyId, error, waitingModal } = useSocietySwitch();
  const accounts = query.data ?? [];

  return (
    <div className="space-y-4">
      <div>
        <h1 className="text-xl font-semibold text-navy">My societies</h1>
        <p className="text-sm text-navy-muted">Everything waiting for you in each society. Updates every 30 seconds.</p>
      </div>
      {query.isLoading && <Loader />}
      {query.isError && <ErrorState message="Couldn't load your societies." onRetry={() => query.refetch()} />}
      {query.data && accounts.length < 2 && (
        <EmptyState title="Only one society" description="This page lists every society your mobile number is linked to." />
      )}
      {error && <p className="text-sm text-danger">{error}</p>}
      <div className="grid gap-3 md:grid-cols-2">
        {accounts.length >= 2 &&
          accounts.map((a) => (
            <SocietyCard key={a.user_id} account={a} busy={busyId === a.user_id} onOpen={() => void switchTo(a.user_id)} />
          ))}
      </div>
      {waitingModal}
    </div>
  );
}

function SocietyCard({ account: a, busy, onOpen }: { account: AccountChoice; busy: boolean; onOpen: () => void }) {
  const stats: { label: string; value: number | null | undefined }[] = [
    { label: "New notifications", value: a.unread_count },
    ...(a.open_complaints != null ? [{ label: "Open complaints", value: a.open_complaints }] : []),
    ...(a.open_todos != null ? [{ label: "To-dos left", value: a.open_todos }] : []),
  ];
  return (
    <div
      className={`rounded border p-4 bg-white space-y-3 ${a.is_current ? "border-navy" : "border-line"}`}
      data-testid="society-card"
    >
      <div className="flex items-start justify-between gap-2">
        <div>
          <p className="font-semibold text-ink">{a.society_name ?? "Society"}</p>
          <p className="text-xs text-navy-muted">{roleNames(a)}</p>
        </div>
        {a.is_current && <span className="rounded bg-navy px-2 py-0.5 text-[11px] font-semibold text-white">You're here</span>}
      </div>
      {a.needs_approval && !a.is_current ? (
        <p className="text-sm text-warning">This phone isn't allowed here yet — opening it asks the Admin.</p>
      ) : (
        <div className="grid grid-cols-3 gap-2">
          {stats.map((s) => (
            <div key={s.label} className="rounded bg-paper p-2 text-center">
              <p className={`text-xl font-semibold ${s.value ? "text-navy" : "text-navy-muted"}`}>{s.value ?? 0}</p>
              <p className="text-[11px] text-navy-muted leading-tight">{s.label}</p>
            </div>
          ))}
        </div>
      )}
      {!a.is_current && (
        <Button className="w-full" variant={a.needs_approval ? "secondary" : "primary"} loading={busy} onClick={onOpen}>
          {a.needs_approval ? "Ask approval & open" : "Open"}
        </Button>
      )}
    </div>
  );
}

import { useId } from "react";
import { Link } from "react-router-dom";
import { roleNames, useMyAccounts } from "@/hooks/useMyAccounts";
import { useSocietySwitch } from "@/hooks/useSocietySwitch";

/** "Switch society" (user-requested): move to another society account on
 * the same mobile without a new OTP. Each other society shows how many new
 * notifications are waiting there. Only shown with 2+ accounts. */
export function SocietySwitcher({ onSwitched }: { onSwitched?: () => void } = {}) {
  const query = useMyAccounts();
  const { switchTo, busyId, error, waitingModal } = useSocietySwitch(onSwitched);
  // Rendered twice (mobile menu + desktop header), so each needs its own id.
  const selectId = useId();

  const accounts = query.data ?? [];
  if (accounts.length < 2) return null;
  const current = accounts.find((a) => a.is_current);
  const newElsewhere = accounts.filter((a) => !a.is_current).reduce((n, a) => n + (a.unread_count ?? 0), 0);

  return (
    <div className="flex flex-col gap-1">
      <label className="sr-only" htmlFor={selectId}>Switch society</label>
      <div className="flex items-center gap-2">
        <select
          id={selectId}
          value={current?.user_id ?? ""}
          disabled={!!busyId}
          onChange={(e) => { if (e.target.value && e.target.value !== current?.user_id) void switchTo(e.target.value); }}
          className="max-w-[16rem] px-2 py-1.5 rounded text-sm border border-white/30 bg-navy text-white md:border-line md:bg-white md:text-navy"
          data-testid="society-switcher"
        >
          {accounts.map((a) => (
            <option key={a.user_id} value={a.user_id}>
              {a.society_name ?? "Society"} — {roleNames(a)}
              {a.needs_approval && !a.is_current ? " (needs approval)" : ""}
              {!a.is_current && (a.unread_count ?? 0) > 0 ? ` · ${a.unread_count} new` : ""}
            </option>
          ))}
        </select>
        {newElsewhere > 0 && (
          <span className="rounded-full bg-danger px-2 py-0.5 text-[11px] font-semibold text-white" title="New in your other societies">
            {newElsewhere} new
          </span>
        )}
      </div>
      <Link to="/my-societies" className="text-xs underline text-white/80 md:text-navy">All my societies</Link>
      {error && <p className="text-xs text-danger">{error}</p>}
      {waitingModal}
    </div>
  );
}

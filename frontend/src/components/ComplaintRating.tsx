import { useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { complaintsApi } from "@/api/complaints";
import type { ComplaintForRatingOut } from "@/api/reports";
import { apiErrorMessage } from "@/components/States";
import { Button } from "@/components/Button";

export function StarPicker({ value, onChange }: { value: number; onChange: (n: number) => void }) {
  return (
    <div className="flex gap-1">
      {[1, 2, 3, 4, 5].map((n) => (
        <button
          key={n}
          type="button"
          onClick={() => onChange(n)}
          aria-label={`${n} star${n > 1 ? "s" : ""}`}
          className={`text-xl leading-none ${n <= value ? "text-amber-500" : "text-line"}`}
        >
          ★
        </button>
      ))}
    </div>
  );
}

/** Rate a resolved complaint (final once submitted) — used on the
 * Resident's Complaints page, where they'd look for it, and in Reports. */
export function ComplaintRatingCell({ item }: { item: ComplaintForRatingOut }) {
  const queryClient = useQueryClient();
  const [draft, setDraft] = useState(0);
  const [error, setError] = useState<string | null>(null);
  const submit = useMutation({
    mutationFn: (rating: number) => complaintsApi.rate(item.complaint_id, rating),
    onSuccess: () => {
      setError(null);
      void queryClient.invalidateQueries({ queryKey: ["reports", "rateable-complaints"] });
      void queryClient.invalidateQueries({ queryKey: ["reports", "manager-performance"] });
    },
    onError: (e) => setError(apiErrorMessage(e, "Couldn't submit the rating.")),
  });

  if (item.rating != null) return <span className="text-amber-500">{"★".repeat(item.rating)}</span>;
  if (!item.resolved_manager_id) return <span className="text-xs text-navy-muted">Not assigned to a Manager</span>;
  return (
    <div className="space-y-1">
      <div className="flex items-center gap-3">
        <StarPicker value={draft} onChange={setDraft} />
        <Button variant="secondary" loading={submit.isPending} disabled={!draft} onClick={() => submit.mutate(draft)}>
          Submit
        </Button>
      </div>
      {error && <p className="text-xs text-danger">{error}</p>}
    </div>
  );
}

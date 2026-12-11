import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { societiesApi, type SocietyOut } from "@/api/societies";
import { Loader, EmptyState, ErrorState, apiErrorMessage } from "@/components/States";
import { Table } from "@/components/Table";
import { Button } from "@/components/Button";

/** Societies suspended from the main Societies list — reactivating one
 * puts it straight back there. */
export function SuspendedSocieties() {
  const queryClient = useQueryClient();
  const [error, setError] = useState<string | null>(null);

  const societiesQuery = useQuery({
    queryKey: ["platform", "societies"],
    queryFn: () => societiesApi.list().then((r) => r.data),
  });
  const suspended = societiesQuery.data?.filter((s) => s.status === "SUSPENDED");

  const activate = useMutation({
    mutationFn: (society: SocietyOut) => societiesApi.updateStatus(society.id, "ACTIVE"),
    onSuccess: () => {
      setError(null);
      void queryClient.invalidateQueries({ queryKey: ["platform", "societies"] });
    },
    onError: (e) => setError(apiErrorMessage(e, "Couldn't activate this society.")),
  });

  return (
    <div className="space-y-4">
      <div>
        <h1 className="text-xl font-semibold text-navy">Suspended Societies</h1>
        <p className="text-sm text-navy-muted">
          Hidden from the main Societies list. Activate one to bring it back there.
        </p>
      </div>

      {societiesQuery.isLoading && <Loader />}
      {societiesQuery.isError && (
        <ErrorState message="Couldn't load societies." onRetry={() => societiesQuery.refetch()} />
      )}
      {suspended && suspended.length === 0 && <EmptyState title="No suspended societies" />}
      {suspended && suspended.length > 0 && (
        <Table<SocietyOut>
          keyFor={(s) => s.id}
          columns={[
            { header: "Name", render: (s) => <span className="font-medium">{s.name}</span> },
            { header: "Code", render: (s) => s.code },
            { header: "City", render: (s) => s.city ?? "—" },
            { header: "Structure", render: (s) => (s.structure_type === "BUNGALOW" ? "Bungalow" : "Flats") },
            {
              header: "",
              render: (s) => (
                <div className="flex justify-end">
                  <Button
                    loading={activate.isPending && activate.variables?.id === s.id}
                    onClick={() => activate.mutate(s)}
                  >
                    Activate
                  </Button>
                </div>
              ),
            },
          ]}
          rows={suspended}
        />
      )}
      {error && <p className="text-sm text-danger">{error}</p>}
    </div>
  );
}

import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { expenseBillsApi, type ExpenseBillOut } from "@/api/expenseBills";
import { uploadsApi } from "@/api/uploads";
import { Loader, EmptyState, ErrorState, apiErrorMessage } from "@/components/States";
import { Badge } from "@/components/Badge";
import { ExpenseDecisions } from "@/components/ExpenseDecisions";
import { Table } from "@/components/Table";
import { Button } from "@/components/Button";
import { Modal } from "@/components/Modal";
import { Input } from "@/components/Input";
import { AuthenticatedImage } from "@/components/AuthenticatedImage";

/** Audit finding: POST /expense-bills/draft (Role.MANAGER, Section 23)
 * had no frontend page at all — Admin's own ExpenseBills empty-state
 * copy ("Bills created here or drafted by the Manager show up here")
 * already expected this to exist. Same list/create/detail shape as
 * Admin's page, minus the Admin-only Finalize action: a Manager drafts,
 * Admin finalizes (sends it for Sub-admin approval). */
export function ManagerExpenseBills() {
  const queryClient = useQueryClient();
  const [creating, setCreating] = useState(false);
  const [detailId, setDetailId] = useState<string | null>(null);

  const billsQuery = useQuery({
    queryKey: ["manager", "expense-bills"],
    queryFn: () => expenseBillsApi.list().then((r) => r.data),
  });

  return (
    <div className="space-y-4">
      <div className="flex items-center justify-between">
        <h1 className="text-xl font-semibold text-navy">Expense Bills</h1>
        <Button onClick={() => setCreating(true)}>Draft a bill</Button>
      </div>

      {billsQuery.isLoading && <Loader />}
      {billsQuery.isError && (
        <ErrorState message="Couldn't load expense bills." onRetry={() => billsQuery.refetch()} />
      )}
      {billsQuery.data && billsQuery.data.items.length === 0 && (
        <EmptyState title="No expense bills yet" description="Draft one here for the Admin to review and finalize." />
      )}
      {billsQuery.data && billsQuery.data.items.length > 0 && (
        <Table<ExpenseBillOut>
          keyFor={(b) => b.id}
          columns={[
            { header: "Title", render: (b) => <span className="font-medium">{b.title}</span> },
            { header: "Category", render: (b) => b.category ?? "—" },
            { header: "Amount", render: (b) => `₹${b.amount.toLocaleString("en-IN")}` },
            { header: "Status", render: (b) => <Badge status={b.status}>{b.status.replace("_", " ")}</Badge> },
            {
              header: "",
              render: (b) => (
                <div className="flex justify-end">
                  <Button variant="secondary" onClick={() => setDetailId(b.id)}>Details</Button>
                </div>
              ),
            },
          ]}
          rows={billsQuery.data.items}
        />
      )}

      {creating && (
        <DraftBillModal
          onClose={() => setCreating(false)}
          onSuccess={() => {
            setCreating(false);
            void queryClient.invalidateQueries({ queryKey: ["manager", "expense-bills"] });
          }}
        />
      )}

      {detailId && <BillDetailModal id={detailId} onClose={() => setDetailId(null)} />}
    </div>
  );
}

function BillDetailModal({ id, onClose }: { id: string; onClose: () => void }) {
  const detailQuery = useQuery({
    queryKey: ["manager", "expense-bill-detail", id],
    queryFn: () => expenseBillsApi.detail(id).then((r) => r.data),
  });

  return (
    <Modal open onClose={onClose} title={detailQuery.data?.bill.title ?? "Expense bill"}>
      {detailQuery.isLoading && <Loader />}
      {detailQuery.data && (
        <div className="space-y-3 text-sm">
          {detailQuery.data.bill.description && (
            <p className="text-navy-muted whitespace-pre-wrap">{detailQuery.data.bill.description}</p>
          )}
          <div className="flex justify-between">
            <span className="text-navy-muted">Amount</span>
            <span className="font-medium">₹{detailQuery.data.bill.amount.toLocaleString("en-IN")}</span>
          </div>
          <div className="flex justify-between">
            <span className="text-navy-muted">Status</span>
            <Badge status={detailQuery.data.bill.status}>{detailQuery.data.bill.status.replace("_", " ")}</Badge>
          </div>
          {detailQuery.data.bill.status === "PENDING_APPROVAL" && (
            <div className="flex justify-between">
              <span className="text-navy-muted">Sub-admin approvals</span>
              <span>{detailQuery.data.approve_count} / {detailQuery.data.active_subadmin_count} (needs {detailQuery.data.approvals_needed})</span>
            </div>
          )}
          <ExpenseDecisions decisions={detailQuery.data.decisions ?? []} />
          <div>
            <p className="text-navy-muted mb-1">Bill image</p>
            {detailQuery.data.bill.bill_image_key ? (
              <AuthenticatedImage src={expenseBillsApi.imageUrl(id)} alt="Bill" />
            ) : (
              <p className="text-xs text-navy-muted">No image on file.</p>
            )}
          </div>
        </div>
      )}
    </Modal>
  );
}

function DraftBillModal({ onClose, onSuccess }: { onClose: () => void; onSuccess: () => void }) {
  const [title, setTitle] = useState("");
  const [description, setDescription] = useState("");
  const [amount, setAmount] = useState("");
  const [category, setCategory] = useState("");
  const [imageFile, setImageFile] = useState<File | null>(null);
  const [billImageKey, setBillImageKey] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const uploadImage = useMutation({
    mutationFn: (file: File) => uploadsApi.expenseBillImage(file),
    onSuccess: (res) => {
      setBillImageKey(res.data.file_url);
      setError(null);
    },
    onError: (e) => setError(apiErrorMessage(e, "Couldn't upload the bill image.")),
  });

  const create = useMutation({
    mutationFn: () =>
      expenseBillsApi.createDraft({
        title: title.trim(),
        description: description.trim() || undefined,
        amount: Number(amount),
        category: category.trim() || undefined,
        bill_image_key: billImageKey!,
      }),
    onSuccess,
    onError: (e) => setError(apiErrorMessage(e, "Couldn't save this draft.")),
  });

  const validAmount = Number(amount) > 0;

  return (
    <Modal open onClose={onClose} title="Draft an expense bill">
      <div className="space-y-4">
        <Input label="Title" value={title} onChange={(e) => setTitle(e.target.value)} />
        <Input label="Category (optional)" value={category} onChange={(e) => setCategory(e.target.value)} />
        <Input
          label="Amount"
          type="number"
          min="0"
          step="0.01"
          value={amount}
          onChange={(e) => setAmount(e.target.value)}
        />
        <div>
          <label className="block text-sm text-navy-muted mb-1">Bill image (mandatory)</label>
          <input
            type="file"
            accept="image/jpeg,image/png"
            onChange={(e) => {
              const file = e.target.files?.[0] ?? null;
              setImageFile(file);
              setBillImageKey(null);
              if (file) uploadImage.mutate(file);
            }}
            className="text-sm"
          />
          {uploadImage.isPending && <p className="text-xs text-navy-muted mt-1">Uploading…</p>}
          {billImageKey && <p className="text-xs text-success mt-1">✓ Bill image uploaded.</p>}
          {imageFile && !billImageKey && !uploadImage.isPending && (
            <p className="text-xs text-danger mt-1">Upload failed — pick the file again.</p>
          )}
        </div>
        <div>
          <label className="block text-sm text-navy-muted mb-1">Description (optional)</label>
          <textarea
            value={description}
            onChange={(e) => setDescription(e.target.value)}
            rows={3}
            className="w-full px-3 py-2 border border-line rounded text-sm text-ink bg-white focus:border-navy"
          />
        </div>
        {error && <p className="text-sm text-danger">{error}</p>}
        <div className="flex gap-2 justify-end pt-2">
          <Button variant="secondary" onClick={onClose}>Cancel</Button>
          <Button
            loading={create.isPending}
            disabled={!title.trim() || !validAmount || !billImageKey}
            onClick={() => create.mutate()}
          >
            Save draft
          </Button>
        </div>
      </div>
    </Modal>
  );
}

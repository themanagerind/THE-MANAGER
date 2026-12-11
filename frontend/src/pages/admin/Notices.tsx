import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { noticesApi } from "@/api/notices";
import { uploadsApi } from "@/api/uploads";
import { Loader, EmptyState, ErrorState, apiErrorMessage } from "@/components/States";
import { Button } from "@/components/Button";
import { Modal } from "@/components/Modal";
import { Input } from "@/components/Input";
import { AuthenticatedImage } from "@/components/AuthenticatedImage";

export function AdminNotices() {
  const queryClient = useQueryClient();
  const [creating, setCreating] = useState(false);

  const noticesQuery = useQuery({
    queryKey: ["admin", "notices"],
    queryFn: () => noticesApi.list().then((r) => r.data),
  });

  return (
    <div className="space-y-4">
      <div className="flex items-center justify-between">
        <h1 className="text-xl font-semibold text-navy">Notices</h1>
        <Button onClick={() => setCreating(true)}>Post notice</Button>
      </div>

      {noticesQuery.isLoading && <Loader />}
      {noticesQuery.isError && (
        <ErrorState message="Couldn't load notices." onRetry={() => noticesQuery.refetch()} />
      )}
      {noticesQuery.data && noticesQuery.data.items.length === 0 && (
        <EmptyState title="No notices yet" description="Post an announcement for every Resident to see." />
      )}

      <div className="space-y-3">
        {noticesQuery.data?.items.map((n) => (
          <div key={n.id} className="border border-line rounded p-4">
            <div className="flex items-center justify-between mb-1">
              <h2 className="font-medium text-ink">{n.title}</h2>
              <span className="text-xs text-navy-muted">{new Date(n.created_at).toLocaleDateString("en-IN")}</span>
            </div>
            <p className="text-sm text-navy-muted whitespace-pre-wrap">{n.content}</p>
            {n.image_key && (
              <AuthenticatedImage
                src={noticesApi.imageUrl(n.id)}
                alt={n.title}
                className="mt-3 w-full max-h-80 object-contain rounded border border-line"
              />
            )}
          </div>
        ))}
      </div>

      {creating && (
        <CreateNoticeModal
          onClose={() => setCreating(false)}
          onSuccess={() => {
            setCreating(false);
            void queryClient.invalidateQueries({ queryKey: ["admin", "notices"] });
          }}
        />
      )}
    </div>
  );
}

function CreateNoticeModal({ onClose, onSuccess }: { onClose: () => void; onSuccess: () => void }) {
  const [title, setTitle] = useState("");
  const [content, setContent] = useState("");
  const [imageFile, setImageFile] = useState<File | null>(null);
  const [imageKey, setImageKey] = useState<string | null>(null);
  const [imagePreviewUrl, setImagePreviewUrl] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const uploadImage = useMutation({
    mutationFn: (file: File) => uploadsApi.noticeImage(file),
    onSuccess: (res) => {
      setImageKey(res.data.file_url);
      setError(null);
    },
    onError: (e) => setError(apiErrorMessage(e, "Couldn't upload the image.")),
  });

  const create = useMutation({
    mutationFn: () => noticesApi.create(title.trim(), content.trim(), imageKey ?? undefined),
    onSuccess,
    onError: (e) => setError(apiErrorMessage(e, "Couldn't post this notice.")),
  });

  return (
    <Modal open onClose={onClose} title="Post notice">
      <div className="space-y-4">
        <Input label="Title" value={title} onChange={(e) => setTitle(e.target.value)} />
        <div>
          <label className="block text-sm text-navy-muted mb-1">Content</label>
          <textarea
            value={content}
            onChange={(e) => setContent(e.target.value)}
            rows={4}
            className="w-full px-3 py-2 border border-line rounded text-sm text-ink bg-white focus:border-navy"
          />
        </div>
        <div>
          <label className="block text-sm text-navy-muted mb-1">Poster / photo (optional)</label>
          <input
            type="file"
            accept="image/jpeg,image/png"
            onChange={(e) => {
              const file = e.target.files?.[0] ?? null;
              setImageFile(file);
              setImageKey(null);
              setImagePreviewUrl((prev) => {
                if (prev) URL.revokeObjectURL(prev);
                return file ? URL.createObjectURL(file) : null;
              });
              if (file) uploadImage.mutate(file);
            }}
            className="text-sm"
          />
          {uploadImage.isPending && <p className="text-xs text-navy-muted mt-1">Uploading…</p>}
          {imageKey && <p className="text-xs text-success mt-1">✓ Image uploaded.</p>}
          {imageFile && !imageKey && !uploadImage.isPending && (
            <p className="text-xs text-danger mt-1">Upload failed — pick the file again.</p>
          )}
          {imagePreviewUrl && (
            <img src={imagePreviewUrl} alt="Preview" className="mt-2 max-h-40 rounded border border-line" />
          )}
        </div>
        {error && <p className="text-sm text-danger">{error}</p>}
        <div className="flex gap-2 justify-end pt-2">
          <Button variant="secondary" onClick={onClose}>Cancel</Button>
          <Button
            loading={create.isPending}
            disabled={!title.trim() || !content.trim() || uploadImage.isPending || (!!imageFile && !imageKey)}
            onClick={() => create.mutate()}
          >
            Post
          </Button>
        </div>
      </div>
    </Modal>
  );
}

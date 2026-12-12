import { useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { staffApi, type StaffOut } from "@/api/staff";
import { managerTodosApi } from "@/api/managerTodos";
import { Loader, EmptyState, ErrorState, apiErrorMessage } from "@/components/States";
import { Badge } from "@/components/Badge";
import { Table } from "@/components/Table";
import { Button } from "@/components/Button";
import { Input } from "@/components/Input";
import { Modal } from "@/components/Modal";
import { todayLocalIso } from "@/lib/dates";
import { ManagerLoginRequests } from "@/components/ManagerLoginRequests";
import { LOGIN_REQUEST_STATUS_LABEL, type LoginApprovalMode } from "@/api/staff";

/**
 * Manager and Security Guard are third-party hired staff, not Residents —
 * unlike Admin/Resident signup there's no property link and no approval
 * wait: the Admin creating the account here IS the approval, same as
 * Sub-admin promotion is unilateral (see AssignSubAdmin.tsx, the closest
 * existing pattern this mirrors).
 */
export function AdminStaff() {
  const queryClient = useQueryClient();
  const [fullName, setFullName] = useState("");
  const [mobile, setMobile] = useState("");
  const [role, setRole] = useState<"MANAGER" | "SECURITY_GUARD">("MANAGER");
  const [error, setError] = useState<string | null>(null);
  const [dailyTasksFor, setDailyTasksFor] = useState<StaffOut | null>(null);
  const [assignTaskFor, setAssignTaskFor] = useState<StaffOut | null>(null);
  const [phonesFor, setPhonesFor] = useState<StaffOut | null>(null);

  const staffQueryKey = ["admin", "staff"];
  const staffQuery = useQuery({
    queryKey: staffQueryKey,
    queryFn: () => staffApi.list().then((r) => r.data),
  });

  const create = useMutation({
    mutationFn: () => staffApi.create({ full_name: fullName.trim(), mobile: mobile.trim(), role }),
    onSuccess: (res) => {
      setFullName("");
      setMobile("");
      setError(null);
      void queryClient.invalidateQueries({ queryKey: staffQueryKey });
      // Straight into the daily-duty checklist for a new Manager — that's
      // the whole point of creating the account, no separate step needed.
      if (res.data.role === "MANAGER") setDailyTasksFor(res.data);
    },
    onError: (e) => setError(apiErrorMessage(e, "Could not create this account.")),
  });

  const remove = useMutation({
    mutationFn: (userId: string) => staffApi.remove(userId),
    onSuccess: () => void queryClient.invalidateQueries({ queryKey: staffQueryKey }),
  });

  function handleRemove(s: StaffOut) {
    if (window.confirm(`Remove ${s.full_name} as ${s.role === "MANAGER" ? "Manager" : "Security Guard"}?`)) {
      remove.mutate(s.id);
    }
  }

  const mobileValid = /^\d{10}$/.test(mobile.trim());

  return (
    <div className="space-y-6">
      <h1 className="text-xl font-semibold text-navy">Staff</h1>

      <ManagerLoginRequests />

      <div className="space-y-4 rounded border border-line bg-paper p-4 max-w-md">
        <div>
          <label className="block text-sm text-navy-muted mb-1">Role</label>
          <select
            className="w-full px-3 py-2 border border-line rounded text-sm text-ink bg-white focus:border-navy"
            value={role}
            onChange={(e) => setRole(e.target.value as "MANAGER" | "SECURITY_GUARD")}
          >
            <option value="MANAGER">Manager</option>
            <option value="SECURITY_GUARD">Security Guard</option>
          </select>
        </div>
        <Input label="Full name" value={fullName} onChange={(e) => setFullName(e.target.value)} />
        <Input
          label="Mobile number"
          value={mobile}
          onChange={(e) => setMobile(e.target.value.replace(/\D/g, "").slice(0, 10))}
          error={mobile && !mobileValid ? "Enter a valid 10-digit mobile number" : undefined}
        />
        {error && <p className="text-sm text-danger">{error}</p>}
        <div className="flex justify-end">
          <Button
            loading={create.isPending}
            disabled={!fullName.trim() || !mobileValid}
            onClick={() => create.mutate()}
          >
            Add
          </Button>
        </div>
      </div>

      <section className="space-y-2">
        <h2 className="text-sm font-medium text-navy-muted">Current staff</h2>
        {staffQuery.isLoading && <Loader />}
        {staffQuery.isError && (
          <ErrorState message="Couldn't load staff." onRetry={() => staffQuery.refetch()} />
        )}
        {staffQuery.data && staffQuery.data.length === 0 && (
          <EmptyState title="No Manager or Security Guard accounts yet" />
        )}
        {staffQuery.data && staffQuery.data.length > 0 && (
          <Table<StaffOut>
            keyFor={(s) => s.id}
            columns={[
              { header: "Name", render: (s) => s.full_name },
              { header: "Mobile", render: (s) => s.mobile },
              { header: "Role", render: (s) => <Badge status={s.role}>{s.role === "MANAGER" ? "Manager" : "Security Guard"}</Badge> },
              {
                header: "",
                render: (s) => (
                  <div className="flex justify-end gap-3">
                    {s.role === "MANAGER" && (
                      <>
                        <button
                          type="button"
                          onClick={() => setAssignTaskFor(s)}
                          className="text-xs text-navy underline"
                        >
                          Assign Task
                        </button>
                        <button
                          type="button"
                          onClick={() => setDailyTasksFor(s)}
                          className="text-xs text-navy underline"
                        >
                          Daily Tasks
                        </button>
                        <button
                          type="button"
                          onClick={() => setPhonesFor(s)}
                          className="text-xs text-navy underline"
                        >
                          Phones
                        </button>
                      </>
                    )}
                    <button
                      type="button"
                      onClick={() => handleRemove(s)}
                      disabled={remove.isPending}
                      className="text-xs text-danger underline"
                    >
                      Remove
                    </button>
                  </div>
                ),
              },
            ]}
            rows={staffQuery.data}
          />
        )}
      </section>

      {dailyTasksFor && (
        <DailyTasksModal manager={dailyTasksFor} onClose={() => setDailyTasksFor(null)} />
      )}

      {assignTaskFor && (
        <AssignTaskModal manager={assignTaskFor} onClose={() => setAssignTaskFor(null)} />
      )}

      {phonesFor && <ManagerPhonesModal manager={phonesFor} onClose={() => setPhonesFor(null)} />}

      <ManagerLoginSetting />
    </div>
  );
}

/**
 * Audit finding: POST /manager-todos (Role.ADMIN) had no frontend caller
 * anywhere — Admin could only set a Manager's RECURRING daily checklist
 * (DailyTasksModal above), with no way to hand them a single one-off task
 * for just today, which the endpoint (and its own code comment on the
 * daily-tasks flow — "instead of Admin calling assign every single day")
 * implies was meant to exist alongside it.
 */
function AssignTaskModal({ manager, onClose }: { manager: StaffOut; onClose: () => void }) {
  const queryClient = useQueryClient();
  const today = todayLocalIso();
  const [taskSuggestionId, setTaskSuggestionId] = useState("");
  const [taskDate, setTaskDate] = useState(today);
  const [newTaskTitle, setNewTaskTitle] = useState("");
  const [error, setError] = useState<string | null>(null);

  const suggestionsQuery = useQuery({
    queryKey: ["admin", "task-suggestions"],
    queryFn: () => managerTodosApi.taskSuggestions().then((r) => r.data),
  });

  const addTask = useMutation({
    mutationFn: (title: string) => managerTodosApi.addTaskSuggestion(title),
    onSuccess: (res) => {
      setNewTaskTitle("");
      setTaskSuggestionId(res.data.id);
      void queryClient.invalidateQueries({ queryKey: ["admin", "task-suggestions"] });
    },
    onError: (e) => setError(apiErrorMessage(e, "Couldn't add this task.")),
  });

  // A newly typed task is saved and assigned in one go (user-requested) —
  // it used to need "Add" first, and "Assign" stayed disabled until then.
  const typedTitle = newTaskTitle.trim();
  const assign = useMutation({
    mutationFn: async () => {
      let suggestionId = taskSuggestionId;
      if (typedTitle) {
        suggestionId = (await managerTodosApi.addTaskSuggestion(typedTitle)).data.id;
        void queryClient.invalidateQueries({ queryKey: ["admin", "task-suggestions"] });
      }
      return managerTodosApi.assign(manager.id, suggestionId, taskDate);
    },
    onSuccess: onClose,
    onError: (e) => setError(apiErrorMessage(e, "Couldn't assign this task.")),
  });

  return (
    <Modal open onClose={onClose} title={`Assign a task — ${manager.full_name}`}>
      <div className="space-y-4">
        <p className="text-sm text-navy-muted">
          A single task for just this date — for something that repeats, use Daily Tasks instead.
        </p>

        {suggestionsQuery.isLoading && <Loader />}
        {suggestionsQuery.isError && (
          <ErrorState message="Couldn't load tasks." onRetry={() => suggestionsQuery.refetch()} />
        )}

        {suggestionsQuery.data && (
          <div>
            <label className="block text-sm text-navy-muted mb-1">Task</label>
            <select
              className="w-full px-3 py-2 border border-line rounded text-sm text-ink bg-white focus:border-navy"
              value={taskSuggestionId}
              onChange={(e) => setTaskSuggestionId(e.target.value)}
            >
              <option value="">Select a task…</option>
              {suggestionsQuery.data.map((t) => (
                <option key={t.id} value={t.id}>{t.title}</option>
              ))}
            </select>
          </div>
        )}

        <div className="flex gap-2 items-end">
          <div className="flex-1">
            <Input
              label="Or add a new task"
              value={newTaskTitle}
              onChange={(e) => setNewTaskTitle(e.target.value)}
              placeholder="e.g. Repaint the gate"
            />
          </div>
          <Button
            variant="secondary"
            loading={addTask.isPending}
            disabled={!newTaskTitle.trim()}
            onClick={() => addTask.mutate(newTaskTitle.trim())}
          >
            Add
          </Button>
        </div>

        <Input
          label="Date"
          type="date"
          value={taskDate}
          onChange={(e) => setTaskDate(e.target.value)}
        />

        {error && <p className="text-sm text-danger">{error}</p>}

        <div className="flex justify-end gap-2">
          <Button variant="secondary" onClick={onClose}>Cancel</Button>
          <Button loading={assign.isPending} disabled={(!taskSuggestionId && !typedTitle) || !taskDate} onClick={() => assign.mutate()}>
            Assign
          </Button>
        </div>
      </div>
    </Modal>
  );
}

/**
 * The universal daily-duty checklist for one Manager — Admin ticks on
 * whichever of the catalog's tasks apply (or adds a new one), and Save
 * replaces the Manager's whole active set in one call. Each active task
 * then generates that day's to-do automatically on the Manager's side
 * (backend: manager_todo_service._ensure_todays_todos_generated) — Admin
 * never has to re-assign a repeating task day after day again.
 */
function DailyTasksModal({ manager, onClose }: { manager: StaffOut; onClose: () => void }) {
  const queryClient = useQueryClient();
  const [checked, setChecked] = useState<Set<string>>(new Set());
  const [newTaskTitle, setNewTaskTitle] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [initialized, setInitialized] = useState(false);

  const suggestionsQuery = useQuery({
    queryKey: ["admin", "task-suggestions"],
    queryFn: () => managerTodosApi.taskSuggestions().then((r) => r.data),
  });
  const currentQuery = useQuery({
    queryKey: ["admin", "daily-tasks", manager.id],
    queryFn: () => managerTodosApi.dailyTasks(manager.id).then((r) => r.data),
  });

  useEffect(() => {
    if (!initialized && currentQuery.data) {
      setChecked(new Set(currentQuery.data.filter((t) => t.is_active).map((t) => t.task_suggestion_id)));
      setInitialized(true);
    }
  }, [initialized, currentQuery.data]);

  const addTask = useMutation({
    mutationFn: (title: string) => managerTodosApi.addTaskSuggestion(title),
    onSuccess: (res) => {
      setNewTaskTitle("");
      setChecked((prev) => new Set(prev).add(res.data.id));
      void queryClient.invalidateQueries({ queryKey: ["admin", "task-suggestions"] });
    },
    onError: (e) => setError(apiErrorMessage(e, "Couldn't add this task.")),
  });

  // A task typed but not yet "Add"-ed is saved too, instead of being
  // silently dropped when Save is pressed.
  const save = useMutation({
    mutationFn: async () => {
      const ids = new Set(checked);
      const typed = newTaskTitle.trim();
      if (typed) {
        ids.add((await managerTodosApi.addTaskSuggestion(typed)).data.id);
        void queryClient.invalidateQueries({ queryKey: ["admin", "task-suggestions"] });
      }
      return managerTodosApi.setDailyTasks(manager.id, [...ids]);
    },
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["admin", "daily-tasks", manager.id] });
      onClose();
    },
    onError: (e) => setError(apiErrorMessage(e, "Couldn't save the checklist.")),
  });

  function toggle(taskId: string) {
    setChecked((prev) => {
      const next = new Set(prev);
      if (next.has(taskId)) next.delete(taskId);
      else next.add(taskId);
      return next;
    });
  }

  const isLoading = suggestionsQuery.isLoading || currentQuery.isLoading;

  return (
    <Modal open onClose={onClose} title={`Daily Tasks — ${manager.full_name}`}>
      <div className="space-y-4">
        <p className="text-sm text-navy-muted">
          Only work that repeats every day. Tick whichever apply — each one shows up in{" "}
          {manager.full_name}&apos;s to-do list automatically, every day, until unticked.
        </p>

        {isLoading && <Loader />}
        {(suggestionsQuery.isError || currentQuery.isError) && (
          <ErrorState
            message="Couldn't load the task checklist."
            onRetry={() => {
              void suggestionsQuery.refetch();
              void currentQuery.refetch();
            }}
          />
        )}

        {suggestionsQuery.data && currentQuery.data && (
          <div className="max-h-64 overflow-y-auto space-y-2 border border-line rounded p-3">
            {suggestionsQuery.data.map((t) => (
              <label key={t.id} className="flex items-center gap-2 text-sm text-ink">
                <input
                  type="checkbox"
                  checked={checked.has(t.id)}
                  onChange={() => toggle(t.id)}
                  className="h-4 w-4"
                />
                {t.title}
              </label>
            ))}
          </div>
        )}

        <div className="flex gap-2 items-end">
          <div className="flex-1">
            <Input
              label="Add a new daily task"
              value={newTaskTitle}
              onChange={(e) => setNewTaskTitle(e.target.value)}
              placeholder="e.g. Swimming pool chlorine check"
            />
          </div>
          <Button
            variant="secondary"
            loading={addTask.isPending}
            disabled={!newTaskTitle.trim()}
            onClick={() => addTask.mutate(newTaskTitle.trim())}
          >
            Add
          </Button>
        </div>

        {error && <p className="text-sm text-danger">{error}</p>}

        <div className="flex justify-end gap-2">
          <Button variant="secondary" onClick={onClose}>Cancel</Button>
          <Button loading={save.isPending} onClick={() => save.mutate()}>Save</Button>
        </div>
      </div>
    </Modal>
  );
}


/** When a Manager's login needs the Admin/Sub-admin to Allow it (user-requested). */
function ManagerLoginSetting() {
  const queryClient = useQueryClient();
  const query = useQuery({
    queryKey: ["staff", "login-settings"],
    queryFn: () => staffApi.loginSettings().then((r) => r.data),
  });
  const [chosen, setChosen] = useState<LoginApprovalMode | null>(null);
  const save = useMutation({
    mutationFn: (mode: LoginApprovalMode) => staffApi.updateLoginSettings(mode),
    onSuccess: () => void queryClient.invalidateQueries({ queryKey: ["staff", "login-settings"] }),
    onError: () => setChosen(null),
  });
  // Shows the new choice straight away; falls back to the saved value if saving fails.
  const mode = chosen ?? query.data?.manager_login_approval;
  const options: { value: LoginApprovalMode; label: string; hint: string }[] = [
    { value: "NEW_DEVICE", label: "Only on a new phone", hint: "Asked once per phone. Logging in again on the same phone needs only the OTP." },
    { value: "EVERY_LOGIN", label: "Every login", hint: "Asked every time the Manager logs in with OTP." },
  ];
  return (
    <section className="space-y-2 rounded border border-line bg-paper p-4 max-w-xl">
      <h2 className="text-sm font-semibold text-navy">Manager login approval</h2>
      <p className="text-xs text-navy-muted">
        You or a Sub-admin must allow a Manager's login. Allowing a phone signs the Manager out of any other phone.
      </p>
      {options.map((o) => (
        <label key={o.value} className="flex items-start gap-2 text-sm cursor-pointer">
          <input
            type="radio"
            name="manager-login-approval"
            checked={mode === o.value}
            disabled={!query.data}
            onChange={() => { setChosen(o.value); save.mutate(o.value); }}
            className="mt-1"
          />
          <span>
            <span className="font-medium text-ink">{o.label}</span>
            <span className="block text-xs text-navy-muted">{o.hint}</span>
          </span>
        </label>
      ))}
      {save.isError && <p className="text-xs text-danger">{apiErrorMessage(save.error, "Couldn't save this setting.")}</p>}
    </section>
  );
}

/** The phones a Manager is (or was) allowed on, plus a lost/stolen-phone
 * "sign out of every phone" (user-requested). */
function ManagerPhonesModal({ manager, onClose }: { manager: StaffOut; onClose: () => void }) {
  const queryClient = useQueryClient();
  const query = useQuery({
    queryKey: ["staff", "devices", manager.id],
    queryFn: () => staffApi.devices(manager.id).then((r) => r.data),
  });
  const signOut = useMutation({
    mutationFn: () => staffApi.signOutEverywhere(manager.id),
    onSuccess: () => void queryClient.invalidateQueries({ queryKey: ["staff", "devices", manager.id] }),
  });
  const fmt = (iso: string | null) =>
    iso ? new Date(iso).toLocaleString("en-IN", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" }) : "—";
  const hasActive = (query.data ?? []).some((d) => d.status === "APPROVED");
  return (
    <Modal open onClose={onClose} title={`Phones — ${manager.full_name}`}>
      <div className="space-y-3">
        {query.isLoading && <Loader />}
        {query.isError && <ErrorState message="Couldn't load phones." onRetry={() => query.refetch()} />}
        {query.data && query.data.length === 0 && (
          <p className="text-sm text-navy-muted">Not allowed on any phone yet — their first login will ask you.</p>
        )}
        {query.data?.map((d) => (
          <div key={d.id} className="rounded border border-line p-2 text-sm">
            <div className="flex items-center justify-between gap-2">
              <span className="font-medium text-ink">{d.device_label}</span>
              <Badge status={d.status === "APPROVED" ? "ACTIVE" : "INACTIVE"}>
                {d.status === "APPROVED" ? "Signed in" : LOGIN_REQUEST_STATUS_LABEL[d.status]}
              </Badge>
            </div>
            <p className="text-xs text-navy-muted">
              Allowed {fmt(d.decided_at)}{d.decided_by_name ? ` by ${d.decided_by_name}` : ""} · last used {fmt(d.last_used_at)}
            </p>
          </div>
        ))}
        {signOut.isError && <p className="text-xs text-danger">{apiErrorMessage(signOut.error, "Couldn't sign them out.")}</p>}
        <div className="flex justify-end gap-2 pt-2">
          <Button variant="secondary" onClick={onClose}>Close</Button>
          <Button
            variant="danger"
            disabled={!hasActive}
            loading={signOut.isPending}
            onClick={() => {
              if (window.confirm(`Sign ${manager.full_name} out of every phone? Their next login will need approval again.`)) {
                signOut.mutate();
              }
            }}
          >
            Sign out of all phones
          </Button>
        </div>
      </div>
    </Modal>
  );
}

import { beforeEach, describe, expect, it, vi } from "vitest";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";

vi.mock("@/api/audit", () => ({
  auditApi: { list: vi.fn(), platform: vi.fn() },
}));
vi.mock("@/api/societies", () => ({
  societiesApi: { list: vi.fn() },
}));

import { auditApi, type AuditLogOut } from "@/api/audit";
import { societiesApi } from "@/api/societies";
import { auditDetailLines } from "@/lib/auditFormat";
import { AdminAuditLog, PlatformAuditLog } from "@/pages/shared/AuditLog";

const row = (over: Partial<AuditLogOut> = {}): AuditLogOut => ({
  id: "1", created_at: "2026-12-12T19:30:00Z", society_id: "s1", society_name: "Green Park",
  actor_user_id: "u1", actor_name: "Asha Admin", actor_role: "ADMIN", action: "accounts.entry_add",
  category: "accounts", outcome: "SUCCESS", summary: "Added a ledger entry", target_type: "account_entry",
  target_id: "e1", target_name: null, details: { amount: 3000, description: "Hall rent" },
  method: "POST", path: "/api/v1/account-entries", status_code: 200, ip: null, ...over,
});

function renderWithClient(ui: React.ReactElement) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(<QueryClientProvider client={client}>{ui}</QueryClientProvider>);
}

const page = (items: AuditLogOut[], total = items.length) =>
  ({ data: { items, total, skip: 0, limit: 20 } }) as never;

describe("auditDetailLines", () => {
  it("labels values, formats rupees and yes/no, and hides ids", () => {
    expect(
      auditDetailLines({
        amount: 3000, approve: false, entry_id: "0b9f0c7e-2c1d-4c55-9a43-8f1f2a3b4c5d",
        resident_id: "0b9f0c7e-2c1d-4c55-9a43-8f1f2a3b4c5d", refused_because: "Requires one of: ['ADMIN']",
        role: "SECURITY_GUARD", manager_login_approval: "EVERY_LOGIN",
      }),
    ).toEqual([
      "Amount: ₹3,000", "Approved: No", "Refused because: Requires one of: ['ADMIN']", "Role: Guard",
      "Setting: Approval on every login",
    ]);
    expect(auditDetailLines(null)).toEqual([]);
  });
});

describe("Audit log page", () => {
  beforeEach(() => {
    vi.mocked(auditApi.list).mockReset();
    vi.mocked(auditApi.platform).mockReset();
    vi.mocked(societiesApi.list).mockReset();
  });

  it("shows who did what in India time, with blocked attempts marked", async () => {
    vi.mocked(auditApi.list).mockResolvedValue(
      page([
        row(),
        row({ id: "2", outcome: "DENIED", summary: "Blocked (no permission): Made a resident Sub-admin", actor_name: "Ravi", actor_role: "RESIDENT", details: null }),
      ]),
    );
    renderWithClient(<AdminAuditLog />);

    expect(await screen.findByText("Added a ledger entry")).toBeInTheDocument();
    expect(screen.getByText("Amount: ₹3,000")).toBeInTheDocument();
    expect(screen.getByText("Description: Hall rent")).toBeInTheDocument();
    expect(screen.getByRole("table")).toHaveTextContent("BlockedBlocked (no permission): Made a resident Sub-admin");
    expect(screen.getAllByText(/13 Dec 2026/).length).toBeGreaterThan(0); // 19:30 UTC on 12 Dec = 1 am IST on 13 Dec
    expect(screen.queryByText("IP")).not.toBeInTheDocument();
    expect(auditApi.platform).not.toHaveBeenCalled();
  });

  it("filters by type and resets to the first page", async () => {
    vi.mocked(auditApi.list).mockResolvedValue(page([row()], 45));
    const user = userEvent.setup();
    renderWithClient(<AdminAuditLog />);
    await screen.findByText("Added a ledger entry");

    await user.click(screen.getByRole("button", { name: "Older" }));
    await waitFor(() => expect(auditApi.list).toHaveBeenLastCalledWith({}, 20, 20));

    await user.selectOptions(screen.getByLabelText("Type"), "staff");
    await waitFor(() => expect(auditApi.list).toHaveBeenLastCalledWith({ category: "staff" }, 0, 20));
  });

  it("platform view lists societies and shows the IP column", async () => {
    vi.mocked(societiesApi.list).mockResolvedValue({ data: [{ id: "s1", name: "Green Park" }] } as never);
    vi.mocked(auditApi.platform).mockResolvedValue(page([row({ ip: "49.36.10.20" })]));
    const user = userEvent.setup();
    renderWithClient(<PlatformAuditLog />);

    expect(await screen.findByText("49.36.10.20")).toBeInTheDocument();
    expect(screen.getByText("IP")).toBeInTheDocument();
    await screen.findByRole("option", { name: "Green Park" });
    await user.selectOptions(screen.getByLabelText("Society"), "s1");
    await waitFor(() => expect(auditApi.platform).toHaveBeenLastCalledWith({ society_id: "s1" }, 0, 20));
    expect(auditApi.list).not.toHaveBeenCalled();
  });
});

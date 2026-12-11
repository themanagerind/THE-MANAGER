import { useQuery } from "@tanstack/react-query";
import { teamApi, type TeamMember } from "@/api/team";
import { Loader, EmptyState, ErrorState } from "@/components/States";
import { AuthenticatedImage } from "@/components/AuthenticatedImage";

function initials(name: string): string {
  const parts = name.trim().split(/\s+/).filter(Boolean);
  return ((parts[0]?.[0] ?? "") + (parts.length > 1 ? parts[parts.length - 1][0] : "")).toUpperCase() || "?";
}

function Initials({ name }: { name: string }) {
  return (
    <div className="w-16 h-16 rounded-full bg-navy/10 text-navy shrink-0 flex items-center justify-center text-lg font-semibold">
      {initials(name)}
    </div>
  );
}

function MemberCard({ member }: { member: TeamMember }) {
  const rows = member.locations.map((l) => l.name).join(", ");
  return (
    <div className={`flex items-center gap-4 rounded border p-4 ${member.in_my_row ? "border-navy bg-navy/5" : "border-line"}`}>
      {member.has_photo ? (
        <AuthenticatedImage
          src={teamApi.photoUrl(member.user_id)}
          alt={member.full_name}
          className="w-16 h-16 rounded-full object-cover shrink-0 border border-line"
          fallback={<Initials name={member.full_name} />}
        />
      ) : (
        <Initials name={member.full_name} />
      )}
      <div className="min-w-0 flex-1 space-y-0.5">
        <div className="flex flex-wrap items-center gap-2">
          <p className="font-medium text-ink truncate">{member.full_name}</p>
          {member.in_my_row && (
            <span className="text-xs px-2 py-0.5 rounded-full bg-navy text-white">Your Row</span>
          )}
        </div>
        <p className="text-sm text-navy-muted">
          {member.role === "ADMIN"
            ? "Admin"
            : member.role === "MANAGER"
              ? "Manager"
              : `Sub-admin${rows ? ` — ${rows}` : ""}`}
        </p>
        <a href={`tel:${member.mobile}`} className="inline-block text-sm text-navy underline">
          {member.mobile}
        </a>
      </div>
    </div>
  );
}

/**
 * Resident-facing directory of the society's Admin, Manager(s) and Sub-admins, so a
 * resident knows whom to contact (and can recognise them by photo, when
 * they've chosen to add one). Sub-admins of the resident's own Row/Wing
 * are listed first and highlighted.
 */
export function ResidentAdministrativeTeam() {
  const teamQuery = useQuery({
    queryKey: ["administrative-team"],
    queryFn: () => teamApi.list().then((r) => r.data),
  });

  const admins = teamQuery.data?.filter((m) => m.role === "ADMIN") ?? [];
  const managers = teamQuery.data?.filter((m) => m.role === "MANAGER") ?? [];
  const subAdmins = teamQuery.data?.filter((m) => m.role === "SUB_ADMIN") ?? [];

  return (
    <div className="space-y-5">
      <h1 className="text-xl font-semibold text-navy">Administrative Team</h1>

      {teamQuery.isLoading && <Loader />}
      {teamQuery.isError && (
        <ErrorState message="Couldn't load the administrative team." onRetry={() => teamQuery.refetch()} />
      )}
      {teamQuery.data && teamQuery.data.length === 0 && (
        <EmptyState
          title="No Admin, Manager or Sub-admin yet"
          description="Your society's Admin, Manager and Sub-admins will show up here once they're appointed."
        />
      )}

      {admins.length > 0 && (
        <section className="space-y-2">
          <h2 className="text-sm font-semibold text-navy-muted">Admin</h2>
          {admins.map((m) => <MemberCard key={m.user_id} member={m} />)}
        </section>
      )}

      {managers.length > 0 && (
        <section className="space-y-2">
          <h2 className="text-sm font-semibold text-navy-muted">Manager</h2>
          {managers.map((m) => <MemberCard key={m.user_id} member={m} />)}
        </section>
      )}

      {subAdmins.length > 0 && (
        <section className="space-y-2">
          <h2 className="text-sm font-semibold text-navy-muted">Sub-admins</h2>
          {subAdmins.map((m) => <MemberCard key={m.user_id} member={m} />)}
        </section>
      )}
    </div>
  );
}

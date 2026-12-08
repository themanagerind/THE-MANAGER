import { Link } from "react-router-dom";
import { useAuth } from "@/auth/AuthContext";

/**
 * Public, static page — reachable logged-out (Login footer) and logged-in
 * (Profile page), so it isn't wrapped in AppShell/ProtectedRoute.
 */
export function About() {
  const { isAuthenticated } = useAuth();

  return (
    <div className="min-h-screen bg-paper px-4 py-10">
      <div className="w-full max-w-lg mx-auto space-y-6">
        <div className="flex flex-col items-center mb-4">
          <img src="/logo.png" alt="Housing Society Manager" className="w-20 h-20 rounded-full mb-3" />
          <h1 className="text-2xl font-bold text-navy tracking-wide">THE MANAGER</h1>
          <p className="mt-2 px-3 py-1 rounded bg-navy/10 text-navy text-xs font-bold uppercase tracking-wide">
            Housing Society Management Service
          </p>
        </div>

        <div className="space-y-4 rounded border border-line bg-white p-5 text-sm text-ink leading-relaxed">
          <p>
            THE MANAGER is a housing society management app built to run the day-to-day work of a residential
            society in one place — maintenance dues, expense bills, complaints, visitor entry at the gate,
            amenity bookings, society notices, and proposals residents vote on.
          </p>
          <p>
            It's built for every role in a society: Residents, the Admin running the society, Sub-admins handling
            a delegated part of it, the Manager coordinating staff and day-to-day operations, the Security Guard
            at the gate, and the Platform Owner operating the app across societies.
          </p>
          <p>
            It works as an installable, offline-capable app (PWA) — a write made while offline (like recording a
            payment or a complaint) is queued on the device and synced automatically once the connection is
            back.
          </p>
        </div>

        <div className="rounded border border-line bg-white p-5 space-y-2 text-sm">
          <h2 className="font-medium text-navy">Legal</h2>
          <p>
            <Link to="/privacy-policy" className="text-navy underline">
              Privacy Policy
            </Link>
            {" "}— what personal data this app collects and your rights over it under India's Digital Personal
            Data Protection Act, 2023.
          </p>
        </div>

        <div className="text-center">
          <Link to={isAuthenticated ? "/profile" : "/login"} className="text-sm text-navy-muted underline">
            {isAuthenticated ? "Back to profile" : "Back to login"}
          </Link>
        </div>
      </div>
    </div>
  );
}

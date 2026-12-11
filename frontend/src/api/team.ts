import { apiClient } from "@/api/client";

export interface TeamLocation {
  id: string;
  name: string;
}

/** One Admin/Manager/Sub-admin on the society's Administrative Team, as a
 * Resident sees it (GET /administrative-team). */
export interface TeamMember {
  user_id: string;
  full_name: string;
  mobile: string;
  role: "ADMIN" | "MANAGER" | "SUB_ADMIN";
  locations: TeamLocation[];
  has_photo: boolean;
  /** Sub-admin whose Row/Wing includes one of this Resident's houses. */
  in_my_row: boolean;
}

export const teamApi = {
  list: () => apiClient.get<TeamMember[]>("/administrative-team"),
  photoUrl: (userId: string) => `/administrative-team/${userId}/photo`,
};

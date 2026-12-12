/** Today's date as YYYY-MM-DD in the device's own time zone. Not
 * toISOString(), which is UTC — in India that's still "yesterday" until
 * 05:30 in the morning. */
export function todayLocalIso(now: Date = new Date()): string {
  const y = now.getFullYear();
  const m = String(now.getMonth() + 1).padStart(2, "0");
  const d = String(now.getDate()).padStart(2, "0");
  return `${y}-${m}-${d}`;
}

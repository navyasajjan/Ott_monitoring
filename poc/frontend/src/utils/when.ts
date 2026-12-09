/** datetime-local inputs (local time, no zone) <-> ISO times for the API (D-122). Empty = no limit. */
export const toLocal = (iso?: string | null) => {
  if (!iso) return "";
  const d = new Date(iso);
  return new Date(d.getTime() - d.getTimezoneOffset() * 60000).toISOString().slice(0, 16);
};
export const toIso = (local: string) => (local ? new Date(local).toISOString() : null);

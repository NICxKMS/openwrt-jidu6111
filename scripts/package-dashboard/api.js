export function read(key, fallback, persistent = false) {
  try { return JSON.parse((persistent ? localStorage : sessionStorage).getItem(key)) ?? fallback; }
  catch { return fallback; }
}
export function write(key, value, persistent = false) {
  try { (persistent ? localStorage : sessionStorage).setItem(key, JSON.stringify(value)); } catch {}
}
const incoming = /^[A-Za-z0-9_-]{32}$/.test(location.hash.slice(1)) ? location.hash.slice(1) : "";
export const token = incoming || read("dashboard-token", "");
if (incoming) {
  write("dashboard-token", incoming);
  history.replaceState(null, "", "/");
}
export async function api(action, payload) {
  const headers = {Authorization: "Bearer " + token};
  const options = {headers, cache:"no-store", signal: AbortSignal.timeout(payload === undefined ? 15000 : 300000)};
  if (payload !== undefined) {
    options.method = "POST";
    headers["Content-Type"] = "application/json";
    options.body = JSON.stringify(payload);
  }
  let response;
  try { response = await fetch("/api/" + action, options); }
  catch { throw new Error("Installer unreachable or request timed out. Check the WSL terminal, then refresh."); }
  let data;
  try { data = await response.json(); } catch { throw new Error("The installer returned an invalid response."); }
  if (!response.ok) {
    const error = new Error(data.message || "Request failed.");
    error.status = response.status;
    error.output = data.output;
    throw error;
  }
  return data;
}

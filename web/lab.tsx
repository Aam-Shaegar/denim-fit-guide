import { DenimClient } from "./sdk.js";
import { renderPortal } from "./portal.js";

const target = document.getElementById("portal")!;
const profile = new URLSearchParams(location.search).get("view") === "profile";
const menu = document.getElementById("lab-controls")!;
const roles: Record<string, string> = {
  technologist: "Технолог",
  manager: "Категорийный менеджер",
  analyst: "Аналитик",
  support: "Поддержка",
  admin: "Администратор",
};
let dispose: undefined | (() => void);
let client: DenimClient | undefined;
let generation = 0;

async function start(role: string) {
  const run = ++generation;
  dispose?.();
  dispose = undefined;
  if (client) void client.close().catch(() => (menu.dataset.expired = "true"));
  client = undefined;
  target.textContent = "Загружаем…";
  try {
    const res = await fetch(profile ? "/lab/session" : "/lab/staff/" + role, {
      method: "POST",
      signal: AbortSignal.timeout(4500),
    });
    if (!res.ok) throw new Error("session");
    const session = await res.json();
    const active = new DenimClient(session);
    if (run !== generation) {
      await active.close();
      return;
    }
    client = active;
    dispose = renderPortal(target, client);
  } catch {
    if (run !== generation) return;
    target.textContent = "Не удалось открыть сессию. ";
    const retry = document.createElement("button");
    retry.textContent = "Повторить";
    retry.onclick = () => start(role);
    target.append(retry);
  }
}
window.addEventListener("pagehide", () => {
  generation++;
  if (client)
    void fetch("/v1/session", {
      method: "DELETE",
      keepalive: true,
      headers: { Authorization: "Bearer " + client.session.access_token },
    }).catch(() => {
      menu.dataset.expired = "true";
    });
});
window.addEventListener("pageshow", (event) => {
  if (event.persisted) location.reload();
});
if (!profile) {
  const label = document.createElement("label");
  label.textContent = "Роль на локальном стенде";
  const select = document.createElement("select");
  for (const [role, title] of Object.entries(roles))
    select.add(new Option(title, role));
  label.append(select);
  menu.append(label);
  select.onchange = () => start(select.value);
}
document.querySelectorAll<HTMLAnchorElement>(".navlinks a")[
  profile ? 1 : 2
].className = "active";
start(profile ? "shopper" : "technologist");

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
  if (client) void client.close().catch(() => (menu.dataset.expired = "true"));
  target.textContent = "Загружаем…";
  try {
    const res = await fetch(profile ? "/lab/session" : "/lab/staff/" + role, {
      method: "POST",
    });
    if (!res.ok) throw new Error("session");
    const session = await res.json();
    if (run !== generation) return;
    client = new DenimClient(session);
    dispose = renderPortal(target, client);
  } catch {
    target.textContent = "Не удалось открыть сессию. ";
    const retry = document.createElement("button");
    retry.textContent = "Повторить";
    retry.onclick = () => start(role);
    target.append(retry);
  }
}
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

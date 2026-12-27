import type { components } from "./api.js";
import type { Shop, Session } from "./sdk";
import { finishSession } from "./session.js";

type Models = components["schemas"];
const manualSelection = new EventTarget();

function byId<T extends HTMLElement = HTMLElement>(id: string) {
  return document.getElementById(id) as T;
}
const names: Record<string, string> = {
  "B410-29-32": "W29/L32",
  "B410-30-32": "W30/L32",
};
const sizes = Array.from(
  document.querySelectorAll<HTMLButtonElement>("[data-sku]"),
);
const preset = new URLSearchParams(location.search);
const disabled = preset.get("widget") === "off";
type Line = { sku: string; decision?: string; visit?: string };
type Fitting = Line & { line: string; start: string };
let pending: Fitting | undefined;
const form = byId<HTMLFormElement>("fitting");
const receipt = byId("receipt");
async function submitFit(
  item: Fitting,
  feedback?: Record<string, string>,
  exchange = false,
) {
  const res = await fetch("/lab/fitting", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ ...item, feedback, exchange }),
    signal: AbortSignal.timeout(7000),
  });
  if (!res.ok) throw new Error("event");
}
form.onsubmit = async (e) => {
  e.preventDefault();
  if (!pending) return;
  const submit = form.querySelector("button")!;
  if (submit.disabled) return;
  submit.disabled = true;
  const data = new FormData(form);
  const exchange = data.has("exchange");
  const feedback = Object.fromEntries(
    ["waist", "hip", "inseam"].map((k) => [k, String(data.get(k))]),
  );
  try {
    await submitFit(pending, feedback, exchange);
    receipt.textContent = exchange
      ? "Оценка сохранена. Обмен связан с исходной парой."
      : "Оценка сохранена.";
    pending = undefined;
    form.hidden = true;
    form.reset();
    save();
  } catch {
    receipt.textContent = "Не удалось записать оценку. Повторите отправку.";
  } finally {
    submit.disabled = false;
  }
};
const cartNotice = byId("cart-notice");
function warnCart(message: string) {
  cartNotice.textContent = message;
  cartNotice.hidden = false;
}
function memoryOnly() {
  warnCart(
    "Браузер ограничил хранение. Корзина доступна только до закрытия страницы.",
  );
}
function validLine(value: unknown): value is Line {
  if (
    !value ||
    typeof value !== "object" ||
    !("sku" in value) ||
    typeof value.sku !== "string" ||
    !Object.hasOwn(names, value.sku)
  )
    return false;
  for (const [key, field] of Object.entries(value)) {
    if (
      !["sku", "decision", "visit"].includes(key) ||
      typeof field !== "string" ||
      !/^[a-zA-Z0-9._-]{1,80}$/.test(field)
    )
      return false;
  }
  return true;
}
function restoreCart(): Line[] {
  let saved: string | null;
  try {
    saved = localStorage.getItem("denim-cart");
  } catch {
    memoryOnly();
    return [];
  }
  if (saved === null) return [];
  try {
    const lines: unknown = JSON.parse(saved);
    if (!Array.isArray(lines) || !lines.every(validLine))
      throw new Error("cart");
    return lines;
  } catch {
    warnCart("Не удалось прочитать прежнюю корзину. Соберите её заново.");
    return [];
  }
}
let cart: Line[] = restoreCart();
let selected: Line | undefined;
let visit: string | undefined;
const status = byId("selection");
const lab = byId("lab-status");
function announce(text: string) {
  status.textContent = text;
}
function save(persist = true) {
  if (persist) {
    try {
      localStorage.setItem("denim-cart", JSON.stringify(cart));
    } catch {
      memoryOnly();
    }
  }
  byId("count").textContent = String(cart.length);
  const target = byId("items");
  target.replaceChildren();
  if (!cart.length) target.textContent = "Пока здесь пусто.";
  cart.forEach((item, i) => {
    const row = document.createElement("p");
    row.textContent = "410 · " + names[item.sku] + " · 6 490 ₽ ";
    const remove = document.createElement("button");
    remove.textContent = "Убрать";
    remove.className = "link";
    remove.onclick = () => {
      cart.splice(i, 1);
      save();
    };
    const deliver = document.createElement("button");
    deliver.textContent = "Провести выдачу на стенде";
    deliver.className = "link deliver";
    deliver.disabled = !!pending;
    const delivery = {
      ...item,
      line: crypto.randomUUID(),
      start: new Date().toISOString(),
    };
    deliver.onclick = async () => {
      if (pending) return;
      pending = delivery;
      deliver.disabled = true;
      try {
        await submitFit(delivery);
        cart = cart.filter((x) => x !== item);
        save();
        form.hidden = false;
        receipt.textContent = "";
      } catch {
        pending = undefined;
        deliver.disabled = false;
        receipt.textContent = "Не удалось провести выдачу. Повторите попытку.";
      }
    };
    row.append(remove, deliver);
    target.append(row);
  });
}
function choose(sku: string, decision?: string) {
  if (!Object.hasOwn(names, sku)) throw new Error("sku");
  if (!decision) manualSelection.dispatchEvent(new Event("change"));
  selected = { sku, decision, visit };
  for (const btn of sizes)
    btn.setAttribute("aria-pressed", String(btn.dataset.sku === sku));
  announce("Выбран " + names[sku] + ".");
}
function highlight(zone: string) {
  const text: Record<string, string[]> = {
    waist: ["Пояс", "Измеряйте ширину застёгнутого пояса без натяжения."],
    inseam: ["Шов", "От пересечения швов до нижнего края штанины."],
    hip: ["Бёдра", "Поперёк изделия на 20 см ниже верхней линии пояса."],
    rise: ["Посадка", "Спереди от пересечения швов до верхнего края пояса."],
  };
  byId("poster").dataset.zone = zone;
  byId("measure-tip").textContent = text[zone][1];
  document.querySelector(".dimension b")!.textContent = text[zone][0];
  for (const button of document.querySelectorAll<HTMLButtonElement>(
    "[data-view]",
  ))
    button.setAttribute("aria-pressed", String(button.dataset.view === zone));
}
for (const btn of sizes) btn.onclick = () => choose(btn.dataset.sku!);
for (const btn of document.querySelectorAll<HTMLButtonElement>("[data-view]"))
  btn.onclick = () => highlight(btn.dataset.view!);
byId("cart").onclick = () => byId<HTMLDialogElement>("bag").showModal();
byId("open-table").onclick = () => byId<HTMLDialogElement>("table").showModal();
save(false);

async function merchant<T>(path: string, method = "GET"): Promise<T> {
  const res = await fetch("/lab/" + path, {
    method,
    signal: AbortSignal.timeout(4500),
  });
  if (!res.ok) throw new Error("shop");
  return res.json();
}
byId("add").onclick = async () => {
  if (!selected) {
    announce("Сначала выберите размер.");
    sizes[0].focus();
    return;
  }
  const item = selected;
  const add = byId<HTMLButtonElement>("add");
  add.disabled = true;
  try {
    const { available } = await merchant<{ available: boolean }>(
      "buy/" + item.sku,
      "POST",
    );
    if (selected !== item) return;
    if (!available) {
      announce(names[item.sku] + " закончился. Выберите другой размер.");
      return;
    }
    cart.push({ ...item, visit: item.visit ?? visit });
    save();
    announce(names[item.sku] + " в корзине.");
  } catch {
    announce("Магазин не смог проверить наличие. Попробуйте ещё раз.");
  } finally {
    add.disabled = false;
  }
};
const host = byId("fit");
window.addEventListener("pageshow", (event) => {
  if (event.persisted) location.reload();
});
async function start() {
  const state = await merchant<{ tie: boolean; available: boolean }>("state");
  byId("w29").textContent = state.tie ? "39,3" : "37,5";
  try {
    if (
      state.available &&
      localStorage.getItem("denim-watch") === "B410-30-32"
    ) {
      announce("W30/L32 снова в наличии.");
      localStorage.removeItem("denim-watch");
    }
  } catch {
    memoryOnly();
  }
  if (disabled) {
    lab.textContent = "Подбор отключён. Размеры и корзина работают отдельно.";
    return;
  }
  const session = await merchant<Session>("session", "POST");
  let destroy: undefined | (() => void);
  window.addEventListener(
    "pagehide",
    () => {
      destroy?.();
      void finishSession(session);
    },
    { once: true },
  );
  const assignment = await fetch("/v1/visits", {
    method: "POST",
    headers: { Authorization: "Bearer " + session.access_token },
    signal: AbortSignal.timeout(3500),
  });
  if (!assignment.ok) throw new Error("assignment");
  const choice: Models["Visit"] = await assignment.json();
  visit = choice.visit_id ?? undefined;
  if (!choice.enabled) {
    host.hidden = true;
    return;
  }
  const [{ DenimClient }, { mount }] = await Promise.all([
    import("./sdk.js"),
    import("./widget.js"),
  ]);
  const client = new DenimClient(session);
  if (visit)
    host.addEventListener(
      "focusin",
      () => {
        void client.send("/v1/visits/open", "POST").catch(() => {
          lab.textContent = "Не удалось записать открытие. Подбор доступен.";
        });
      },
      { once: true },
    );
  const refs: NonNullable<Shop["references"]> = [];
  try {
    const grid = await client.send<Models["Grid"]>("/v1/grid/A-205");
    for (const r of grid.items)
      refs.push({
        id: r.sku,
        label: r.brand + " · " + r.key.style_id + " · " + r.key.size,
        waist: r.garment.waist.mm / 10,
        inseam: r.garment.inseam.mm / 10,
        hip: r.garment.hip ? r.garment.hip.mm / 10 : undefined,
        rise: r.garment.rise ? r.garment.rise.mm / 10 : undefined,
        stretch: r.garment.stretch ?? undefined,
        cut: r.garment.cut ?? "straight",
      });
  } catch {
    lab.textContent = "Справочник недоступен. Введите мерки вручную.";
  }
  try {
    const profile = await client.send<Models["Profile"]>("/v1/profile");
    for (const pair of profile.items)
      refs.push({
        id: pair.id,
        label: pair.label,
        waist: pair.waist_mm / 10,
        inseam: pair.inseam_mm / 10,
        hip: pair.hip_mm ? pair.hip_mm / 10 : undefined,
        rise: pair.rise_mm ? pair.rise_mm / 10 : undefined,
        stretch: pair.stretch ?? undefined,
        cut: pair.cut,
      });
  } catch {
    lab.textContent = "Эталоны профиля недоступны. Подбор по меркам работает.";
  }
  destroy = mount(host, {
    style: "B-410-blue",
    session,
    client,
    manualSelection,
    references: refs,
    onSelectSku: choose,
    onManual: () => sizes[0].focus(),
    onMeasure: highlight,
    onSubscribe: async (sku) => localStorage.setItem("denim-watch", sku),
  });
}
for (const action of ["empty", "tie", "reset"]) {
  byId(action).onclick = async () => {
    try {
      await merchant("scene/" + action, "POST");
      if (action === "empty") {
        lab.textContent = "Остаток W30 теперь равен нулю.";
        return;
      }
      if (action === "reset") {
        cart = [];
        save();
      }
      location.assign("/");
    } catch {
      lab.textContent = "Стенд не отвечает. Повторите попытку.";
    }
  };
}
start().catch(() => {
  host.textContent = "Подбор временно недоступен. Выберите размер вручную.";
});

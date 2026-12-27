import type { components } from "./api.js";
import type { FitClient, Result } from "./sdk.js";
import { SelectionError } from "./comparison.js";
import { mount } from "./widget.js";

type Card = components["schemas"]["CardSession"];
const script = document.currentScript as HTMLScriptElement | null;
const base = script?.src ? new URL(script.src).origin : "";
const element = "denim-guide";

async function request<T>(path: string, options: RequestInit = {}): Promise<T> {
  const timeout = AbortSignal.timeout(3500);
  const response = await fetch(base + "/embed/" + path, {
    ...options,
    mode: "cors",
    credentials: "omit",
    referrerPolicy: "no-referrer",
    cache: "no-store",
    redirect: "error",
    signal: options.signal
      ? AbortSignal.any([options.signal, timeout])
      : timeout,
  });
  if (!response.ok) throw new Error("widget");
  return response.status === 204 ? (undefined as T) : response.json();
}

function values(scope: HTMLElement) {
  return scope instanceof HTMLSelectElement
    ? [...scope.options]
    : Array.from(
        scope.querySelectorAll<HTMLInputElement>('input[type="radio"]'),
      );
}

function select(scope: HTMLElement, sku: string) {
  const matches = values(scope).filter(
    (control) => (control.dataset.sku ?? control.value) === sku,
  );
  const selected = matches[0];
  if (
    matches.length !== 1 ||
    selected.matches(":disabled") ||
    scope.matches(":disabled")
  )
    throw new SelectionError();
  if (selected instanceof HTMLOptionElement) {
    if (!(scope instanceof HTMLSelectElement) || scope.multiple)
      throw new SelectionError();
    scope.selectedIndex = selected.index;
    scope.dispatchEvent(new Event("input", { bubbles: true }));
    scope.dispatchEvent(new Event("change", { bubbles: true }));
    if (scope.isConnected && scope.selectedIndex !== selected.index)
      throw new SelectionError();
  } else {
    selected.click();
    if (selected.isConnected && !selected.checked) throw new SelectionError();
  }
}

class Guide extends HTMLElement {
  static observedAttributes = ["data-style", "data-select"];
  private controller?: AbortController;
  private release?: () => void;

  connectedCallback() {
    void this.load();
  }
  attributeChangedCallback() {
    if (this.isConnected) void this.load();
  }
  disconnectedCallback() {
    this.controller?.abort();
    this.release?.();
    this.release = undefined;
  }

  private async load() {
    this.disconnectedCallback();
    this.hidden = true;
    const style = this.dataset.style;
    const id = this.dataset.select;
    const controls = id ? document.getElementById(id) : null;
    if (!style || !base || (id && !controls)) return;
    const controller = new AbortController();
    this.controller = controller;
    try {
      const data = await request<Card>("start", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ style_id: style }),
        signal: controller.signal,
      });
      const { session, theme } = data;
      const headers = { Authorization: "Bearer " + session.access_token };
      const close = () =>
        void request<void>("session", {
          method: "DELETE",
          headers,
          keepalive: true,
        }).catch(() => this.dispatchEvent(new Event("denim:expired")));
      if (controller.signal.aborted) {
        close();
        return;
      }
      const client: FitClient = {
        compare: (body, key, signal) =>
          request<Result>("compare", {
            method: "POST",
            signal,
            body: JSON.stringify(body),
            headers: {
              ...headers,
              "Content-Type": "application/json",
              "Idempotency-Key": key,
            },
          }),
        available: async (sku) =>
          (
            await request<{ available: boolean }>(
              "stock/" + encodeURIComponent(sku),
              { headers },
            )
          ).available,
      };
      const unmount = mount(this, {
        session,
        theme,
        client,
        style,
        manualSelection: controls ?? this,
        manualLabel: "Выбрать размер в магазине",
        onSelectSku: (sku, decision) => {
          if (controls) {
            if (
              !controls.isConnected ||
              !id ||
              document.getElementById(id) !== controls
            )
              throw new SelectionError();
            select(controls, sku);
          }
          const chosen = new CustomEvent("denim:select", {
            bubbles: true,
            cancelable: !controls,
            detail: { sku, decision, style },
          });
          if (this.dispatchEvent(chosen) && !controls)
            throw new SelectionError();
        },
        onManual: () => {
          const target = id ? document.getElementById(id) : null;
          const focus =
            target instanceof HTMLSelectElement
              ? target
              : target?.querySelector<HTMLInputElement>(
                  'input[type="radio"]:not(:disabled)',
                );
          if (focus) {
            focus.scrollIntoView({ block: "center" });
            focus.focus();
          } else
            this.dispatchEvent(
              new CustomEvent("denim:manual", {
                bubbles: true,
                detail: { style },
              }),
            );
        },
      });
      this.hidden = false;
      const refresh = window.setTimeout(
        () => void this.load(),
        session.expires_in * 1000,
      );
      this.release = () => {
        clearTimeout(refresh);
        unmount();
        close();
      };
    } catch {
      if (!controller.signal.aborted) {
        this.hidden = true;
        this.dispatchEvent(new Event("denim:unavailable", { bubbles: true }));
      }
    }
  }
}

if (script && base && "customElements" in window) {
  if (!customElements.get(element)) customElements.define(element, Guide);
  const attach = () => {
    if (!script.dataset.style || !script.isConnected) return;
    const tag = document.createElement(element);
    tag.dataset.style = script.dataset.style;
    if (script.dataset.select) tag.dataset.select = script.dataset.select;
    if (script.dataset.target)
      document.getElementById(script.dataset.target)?.append(tag);
    else if (document.body.contains(script)) script.before(tag);
  };
  if (document.readyState === "loading")
    document.addEventListener("DOMContentLoaded", attach, { once: true });
  else attach();
}

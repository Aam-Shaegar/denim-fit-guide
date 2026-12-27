import { createRoot } from "react-dom/client";
import type { Shop } from "./sdk.js";
import { surface, Widget } from "./comparison.js";

export function mount(target: HTMLElement, shop: Shop) {
  const root = createRoot(surface(target));
  root.render(<Widget shop={shop} />);
  return () => root.unmount();
}

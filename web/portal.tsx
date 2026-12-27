import { createRoot } from "react-dom/client";
import type { DenimClient } from "./sdk.js";
import { Workspace } from "./workspace.js";

type Run = (operation: () => Promise<unknown>, note?: string) => Promise<void>;
export type Panel = { client: DenimClient; run: Run };

export function renderPortal(target: HTMLElement, client: DenimClient) {
  const root = createRoot(target);
  root.render(<Workspace client={client} />);
  return () => root.unmount();
}

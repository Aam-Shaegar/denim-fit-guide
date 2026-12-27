import { DenimClient, type Session, type Shop } from "../dist/client/sdk.js";
import { mount } from "../dist/client/widget.js";
import { renderPortal } from "../dist/client/portal.js";

export function connect(
  target: HTMLElement,
  portal: HTMLElement,
  session: Session,
  shop: Omit<Shop, "client" | "session">,
) {
  const client = new DenimClient(session);
  const closePortal = renderPortal(portal, client);
  const unmount = mount(target, { ...shop, client, session });
  return async () => {
    closePortal();
    unmount();
    await client.close();
  };
}

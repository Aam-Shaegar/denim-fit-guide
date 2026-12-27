import { DenimClient, type Session, type Shop } from "denim-fit-guide-client";
import { mount } from "denim-fit-guide-client/widget";
import { renderPortal } from "denim-fit-guide-client/portal";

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

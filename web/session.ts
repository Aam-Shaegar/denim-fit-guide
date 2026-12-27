import type { Session } from "./sdk.js";

export async function finishSession(session: Session) {
  try {
    const response = await fetch("/v1/session", {
      method: "DELETE",
      keepalive: true,
      headers: { Authorization: "Bearer " + session.access_token },
    });
    if (response.ok || response.status === 401 || response.status === 403)
      return;
  } catch {
    console.warn("Сервис не ответил при выходе. Сеанс закроется по сроку.");
    return;
  }
  console.warn("Сервис не подтвердил выход. Сеанс закроется по сроку.");
}

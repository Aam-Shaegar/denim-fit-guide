import { createRoot } from "react-dom/client";
import { useEffect, useState } from "react";
import { DenimClient, type Session } from "../sdk.js";
import { finishSession } from "../session.js";
import { Desk } from "./shell.js";
import { Alert, Wordmark } from "./ui.js";

function Preview() {
  const [client, setClient] = useState<DenimClient>();
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    async function start() {
      try {
        const res = await fetch("/lab/staff/admin", {
          method: "POST",
          signal: AbortSignal.timeout(4500),
        });
        if (!res.ok) throw new Error();
        const session: Session = await res.json();
        setClient(new DenimClient(session));
      } catch {
        setFailed(true);
      }
    }
    void start();
  }, []);
  useEffect(() => {
    if (!client) return;
    const close = () => void finishSession(client.session);
    const reload = (event: PageTransitionEvent) => {
      if (event.persisted) location.reload();
    };
    window.addEventListener("pagehide", close);
    window.addEventListener("pageshow", reload);
    const timer = setTimeout(
      () => location.reload(),
      client.session.expires_in * 1000,
    );
    return () => {
      clearTimeout(timer);
      window.removeEventListener("pagehide", close);
      window.removeEventListener("pageshow", reload);
    };
  }, [client]);
  if (!client)
    return (
      <main className="loading-view">
        <Wordmark />
        {failed ? (
          <>
            <Alert>Стенд не отвечает.</Alert>
            <button className="btn quiet" onClick={() => location.reload()}>
              Повторить
            </button>
          </>
        ) : (
          "Открываем пример компании…"
        )}
      </main>
    );
  return (
    <Desk
      identity={{
        ...client.session,
        role: "admin",
        shop: "sample",
        owner: "lab_admin",
      }}
      client={client}
      quit={async () => {
        await client.close();
        location.assign("/");
      }}
      notice={
        <div className="demo-strip">
          <span>Демонстрация · учебные данные</span>
          <a href="/lab/card" target="_blank" rel="noreferrer">
            Тестовая карточка
          </a>
          <a href="/">Витрина</a>
        </div>
      }
    />
  );
}
createRoot(document.getElementById("app")!).render(<Preview />);

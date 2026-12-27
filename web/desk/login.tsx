import { useState, useRef, useEffect, useMemo, type FormEvent } from "react";
import { ArrowRight, Eye, EyeOff, ShieldCheck } from "lucide-react";
import { createRoot } from "react-dom/client";
import { ApiError, DenimClient } from "../sdk.js";
import {
  Alert,
  CopyText,
  Wordmark,
  describe,
  type Identity,
  type Model,
} from "./ui.js";
import { Desk } from "./shell.js";
import { Pattern } from "./pattern.js";

class OfficeClient extends DenimClient {
  headers() {
    return { "X-Fit-Office": "1" };
  }
}

const transport = new OfficeClient({
  session_id: "",
  role: "",
  access_token: "",
  expires_in: 0,
});

function Factor({ entry }: { entry: Model["Enrollment"] }) {
  const grid = useRef<HTMLCanvasElement>(null);
  const size = entry.matrix.length;
  useEffect(() => {
    const painter = grid.current!.getContext("2d");
    if (!painter) return;
    painter.fillStyle = "white";
    painter.fillRect(0, 0, size * 5, size * 5);
    painter.fillStyle = "#101619";
    entry.matrix.forEach((row, y) =>
      row.forEach((on, x) => {
        if (on) painter.fillRect(x * 5, y * 5, 5, 5);
      }),
    );
  }, [entry, size]);
  return (
    <section className="qr-factor">
      <h2>1. Привяжите приложение для кодов</h2>
      <p>
        Откройте приложение для двухфакторной аутентификации. Добавьте учётную
        запись по QR-коду. На активацию есть 10 минут.
      </p>
      <canvas
        ref={grid}
        width={size * 5}
        height={size * 5}
        role="img"
        aria-label="QR-код для настройки входа"
      />
      <details>
        <summary>Ввести ключ вручную</summary>
        <p>
          Код на основе времени, 6 цифр, период 30 секунд. Храните ключ в
          секрете.
        </p>
        <code className="factor-key">{entry.factor}</code>
        <CopyText value={entry.factor} />
      </details>
    </section>
  );
}

function SignIn({
  entry,
  enter,
  notice,
  cancel,
}: {
  entry?: Model["Enrollment"];
  enter: () => Promise<void>;
  notice: string;
  cancel: () => void;
}) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [show, setShow] = useState(false);
  const [login, setLogin] = useState(entry?.owner ?? "");
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget;
    const values = new FormData(form);
    const password = String(values.get("password"));
    const code = String(values.get("code")).trim();
    if (entry && password !== values.get("repeat")) {
      setError("Пароли не совпадают. Введите их ещё раз.");
      return;
    }
    if (
      entry &&
      (password.trim().length < 12 ||
        password.toLowerCase() === login.toLowerCase())
    ) {
      setError("Укажите пароль от 12 знаков, который отличается от логина.");
      return;
    }
    setBusy(true);
    setError("");
    try {
      if (entry)
        await transport.send("/office/activate", "POST", {
          challenge: entry.challenge,
          password,
          code,
        });
      else
        await transport.send("/office/login", "POST", {
          owner: login.trim(),
          password,
          code,
        });
      form.reset();
      await enter();
    } catch (cause) {
      setError(describe(cause));
      const field = form.elements.namedItem("code") as HTMLInputElement;
      field.value = "";
      field.focus();
    } finally {
      setBusy(false);
    }
  }
  return (
    <main className="access">
      <aside className="intro-panel" aria-label="Кабинет компании">
        <Wordmark />
        <div className="intro-graphic">
          <Pattern />
        </div>
        <div className="intro-slogan">
          <p>Для магазинов одежды</p>
          <h2>
            Подбор размера
            <br />
            по любимой паре
          </h2>
          <p>
            Загрузите обмеры джинсов, оформите подсказку в стиле магазина и
            подключите её к карточкам товара.
          </p>
        </div>
      </aside>
      <div className="sign-in">
        <div className="mobile-mark">
          <Wordmark />
        </div>
        <form className="entry-form" onSubmit={submit}>
          <div className="sign-icon">
            <ShieldCheck size={24} />
          </div>
          <h1>{entry ? "Настройка входа" : "Вход в кабинет"}</h1>
          <p>
            {entry ? (
              <>
                Вы приглашены в команду. Ваш логин — <b>{entry.owner}</b>.
              </>
            ) : (
              "Используйте логин сотрудника и код из приложения для аутентификации."
            )}
          </p>
          {entry ? (
            <>
              <Factor entry={entry} />
              <h2>2. Задайте пароль и подтвердите вход</h2>
              <input
                type="hidden"
                name="username"
                value={login}
                autoComplete="username"
              />
            </>
          ) : (
            <label>
              Логин
              <input
                autoComplete="username"
                required
                maxLength={80}
                pattern="[a-zA-Z0-9._\-]{1,80}"
                name="username"
                spellCheck={false}
                autoCapitalize="none"
                value={login}
                onChange={(e) => setLogin(e.target.value)}
              />
            </label>
          )}
          <label>
            {entry ? "Пароль от 12 знаков" : "Пароль"}
            <span className="pass-wrap">
              <input
                name="password"
                type={show ? "text" : "password"}
                required
                minLength={entry ? 12 : 1}
                maxLength={256}
                autoComplete={entry ? "new-password" : "current-password"}
              />
              <button
                type="button"
                className="icon-btn"
                aria-label={show ? "Скрыть пароль" : "Показать пароль"}
                onClick={() => setShow(!show)}
              >
                {show ? <EyeOff size={19} /> : <Eye size={19} />}
              </button>
            </span>
          </label>
          {entry && (
            <label>
              Повторите пароль
              <input
                name="repeat"
                type={show ? "text" : "password"}
                autoComplete="new-password"
                required
                maxLength={256}
              />
            </label>
          )}
          <label>
            Одноразовый код
            <input
              name="code"
              className="digits"
              inputMode="numeric"
              pattern="[0-9]{6}"
              maxLength={6}
              placeholder="000000"
              autoComplete="one-time-code"
              required
            />
          </label>
          {(error || notice) && <Alert>{error || notice}</Alert>}
          <button className="btn primary" disabled={busy}>
            {busy ? "Проверяем…" : entry ? "Активировать доступ" : "Войти"}
            <ArrowRight size={18} />
          </button>
          {entry ? (
            <button className="btn plain" type="button" onClick={cancel}>
              Вернуться ко входу
            </button>
          ) : (
            <details>
              <summary>Нет доступа к кабинету?</summary>
              <p>
                Попросите администратора компании выпустить новую ссылку. После
                сброса пароля привяжите приложение для кодов заново. Если
                потерян доступ единственного администратора, обратитесь к
                оператору установки.
              </p>
            </details>
          )}
        </form>
      </div>
    </main>
  );
}

function Login({ invitation }: { invitation: string | null }) {
  const [identity, setIdentity] = useState<Identity>();
  const [enrollment, setEnrollment] = useState<Model["Enrollment"]>();
  const [loading, setLoading] = useState(true);
  const [notice, setNotice] = useState("");
  const refresh = async () => {
    const result = await transport.send<Identity>("/office/me");
    setEnrollment(undefined);
    setNotice("");
    setIdentity(result);
  };
  const client = useMemo(
    () =>
      identity
        ? new OfficeClient({ ...identity, access_token: "" })
        : undefined,
    [identity],
  );
  useEffect(() => {
    document.title = "Вход в кабинет · Denim Fit Guide";
    async function init() {
      try {
        if (invitation !== null) {
          if (!/^[a-zA-Z0-9_-]{43}$/.test(invitation))
            throw new ApiError(403, "invitation");
          setEnrollment(
            await transport.send<Model["Enrollment"]>(
              "/office/enroll",
              "POST",
              { ticket: invitation },
            ),
          );
        } else await refresh();
      } catch (error) {
        if (
          invitation !== null ||
          !(error instanceof ApiError && error.status === 403)
        )
          setNotice(describe(error));
      } finally {
        setLoading(false);
      }
    }
    void init();
  }, []);
  useEffect(() => {
    if (!identity) return;
    const expire = () => {
      document.title = "Вход в кабинет · Denim Fit Guide";
      setNotice("Сеанс завершён. Войдите заново.");
      setIdentity(undefined);
    };
    const timer = window.setTimeout(expire, identity.expires_in * 1000);
    let ended = false;
    const verify = async () => {
      if (document.hidden) return;
      try {
        const session = await transport.send<Identity>("/office/me");
        if (!ended && session.session_id !== identity.session_id) expire();
      } catch (error) {
        if (
          !ended &&
          error instanceof ApiError &&
          [401, 403].includes(error.status)
        )
          expire();
      }
    };
    const heartbeat = setInterval(verify, 60000);
    window.addEventListener("pageshow", verify);
    document.addEventListener("visibilitychange", verify);
    return () => {
      ended = true;
      window.clearTimeout(timer);
      clearInterval(heartbeat);
      window.removeEventListener("pageshow", verify);
      document.removeEventListener("visibilitychange", verify);
    };
  }, [identity]);
  if (loading)
    return (
      <main className="loading-view" role="status">
        <Wordmark />
        Проверяем доступ…
      </main>
    );
  if (!identity || !client)
    return (
      <SignIn
        entry={enrollment}
        enter={refresh}
        notice={notice}
        cancel={() => {
          setEnrollment(undefined);
          setNotice("");
        }}
        key={enrollment ? "enroll" : "login"}
      />
    );
  return (
    <Desk
      identity={identity}
      client={client}
      quit={async () => {
        await transport.send("/office/logout", "POST");
        document.title = "Вход в кабинет · Denim Fit Guide";
        setIdentity(undefined);
        setNotice("");
      }}
    />
  );
}

const root = createRoot(document.getElementById("app")!);
let generation = 0;

function start() {
  const fragment = location.hash;
  const invitation = fragment.startsWith("#activate=")
    ? fragment.slice(10)
    : null;
  if (fragment || location.search)
    history.replaceState(null, "", location.pathname);
  root.render(<Login key={++generation} invitation={invitation} />);
}
window.addEventListener("hashchange", () => {
  if (location.hash.startsWith("#activate=")) start();
});
start();

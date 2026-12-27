import { useEffect, useRef, useState, type ReactNode } from "react";
import {
  Activity,
  ArrowRight,
  BadgeCheck,
  BookOpen,
  ChartNoAxesCombined,
  Check,
  ChevronRight,
  CircleCheck,
  CircleDashed,
  Clock3,
  Gauge,
  House,
  LayoutGrid,
  LogOut,
  Menu,
  Palette,
  PackageOpen,
  Braces,
  RefreshCw,
  Settings2,
  Users,
  X,
  type LucideIcon,
} from "lucide-react";
import { HealthPanel, Workspace } from "../workspace.js";
import { Comparison, Pilot, type Economics } from "../analytics.js";
import { ApiError, type DenimClient } from "../sdk.js";
import { Journal, Preferences, Team } from "./settings.js";
import { Catalog } from "./catalog.js";
import { Branding } from "./branding.js";
import { Installation, showing } from "./installation.js";
import { Pattern } from "./pattern.js";
import {
  Alert,
  amount,
  describe,
  roles,
  Wordmark,
  type Company,
  type Control,
  type Identity,
  type Task,
} from "./ui.js";

const pages = {
  home: ["Обзор", House],
  catalog: ["Каталог", PackageOpen],
  appearance: ["Оформление", Palette],
  install: ["Подключение", Braces],
  team: ["Команда", Users],
  options: ["Настройки", Settings2],
  analytics: ["Эксперименты", ChartNoAxesCombined],
  health: ["Состояние", Activity],
  log: ["Журнал действий", BookOpen],
  work: ["Рабочая область", LayoutGrid],
} satisfies Record<string, [string, LucideIcon]>;
type Page = keyof typeof pages;
type Navigate = (page: Page) => void;
type Group = [string, Page[]];
const adminMenu: Group[] = [
  ["Магазин", ["home", "catalog", "appearance", "install", "team", "options"]],
  ["Контроль", ["analytics", "health", "log"]],
];

function Overview({
  status,
  health,
  accounts,
  go,
}: Control & { go: Navigate }) {
  const routes = (items: [string, boolean, Page][]) =>
    items.map(([label, ready, key]) => (
      <button key={label} className="route-row" onClick={() => go(key)}>
        {ready ? (
          <CircleCheck className="positive" aria-label="Готово" size={20} />
        ) : (
          <CircleDashed size={20} />
        )}
        <span>{label}</span>
        <ChevronRight size={18} />
      </button>
    ));
  const shown = showing(status);
  const items: [string, boolean, Page][] = [
    ["Сохранить оформление", Boolean(status.draft), "appearance"],
    ["Указать адрес витрины", status.domains.length > 0, "options"],
    ["Загрузить сетку и остатки", status.inventory.in_stock > 0, "catalog"],
    ["Проверить подбор на товаре", status.verified, "appearance"],
    ["Опубликовать виджет", shown, "install"],
  ];
  const checks: [string, boolean, Page][] = [
    [
      "Назначить второго администратора",
      accounts.members.filter((x) => x.state === "active" && x.role === "admin")
        .length >= 2,
      "team",
    ],
    ["Проверить приём данных", Boolean(health?.source.current), "health"],
  ];
  const stats: [string, number | undefined, string][] = [
    ["Карточки", status.inventory.styles, "с актуальными обмерами"],
    [
      "Есть в наличии",
      status.inventory.in_stock,
      "из " + amount(status.inventory.variants) + " SKU",
    ],
    ["Сравнения", health?.usage.comparisons, "за текущий месяц"],
    ["Выданные заказы", health?.usage.delivered_units, "товаров за месяц"],
  ];
  return (
    <>
      <div className="page-head">
        <div>
          <h1>{status.draft?.name ?? "Обзор компании"}</h1>
          <p>Показатели магазина и настройки подбора размеров.</p>
        </div>
      </div>
      <div className="hero">
        <div>
          <span className="overline">
            <span className={shown ? "lamp on" : "lamp"} />{" "}
            {shown ? "Виджет включён" : "Подготовка витрины"}
          </span>
          <h2>
            {shown
              ? "Сравнение по меркам доступно"
              : "Настройте подбор для своего магазина"}
          </h2>
          <p>
            {shown
              ? "Следите за обмерами, доступностью размеров и обращениями покупателей."
              : "Подключите сайт, назначьте роли и проверьте данные перед запуском."}
          </p>
          <button
            className="btn pale"
            onClick={() =>
              go(
                shown
                  ? "install"
                  : (items.find(([, done]) => !done)?.[2] ?? "install"),
              )
            }
          >
            {shown ? "Код подключения" : "Продолжить настройку"}
            <ArrowRight size={17} />
          </button>
        </div>
        <Pattern />
      </div>
      <div className="stats">
        {stats.map(([label, value, hint]) => (
          <article key={label}>
            <span>{label}</span>
            <strong>{value == null ? "—" : amount(value)}</strong>
            <small>{hint}</small>
          </article>
        ))}
      </div>
      <div className="two-col">
        <section className="panel">
          <div className="line">
            <h2>
              План запуска · {items.filter(([, done]) => done).length} из{" "}
              {items.length}
            </h2>
            <BadgeCheck size={21} />
          </div>
          {routes(items)}
        </section>
        <section className="panel">
          <div className="line">
            <h2>Работа сервиса</h2>
            <Gauge size={21} />
          </div>
          <dl className="rights compact">
            <div>
              <dt>Сетка</dt>
              <dd>{status.catalog_version ?? "Не загружена"}</dd>
            </div>
            <div>
              <dt>Задания</dt>
              <dd>
                {health
                  ? health.queue.pending + health.queue.running + " в очереди"
                  : "Нет данных"}
              </dd>
            </div>
            <div>
              <dt>Эксперимент</dt>
              <dd>{status.experiment ? "Идёт набор" : "Нет набора"}</dd>
            </div>
          </dl>
          {routes(checks)}
          <button className="link" onClick={() => go("log")}>
            Открыть журнал <ArrowRight size={16} />
          </button>
        </section>
      </div>
    </>
  );
}

function Analytics({ client, run, health }: Control) {
  const [data, setData] = useState<Economics>();
  const load = () => client.send<Economics>("/v1/analytics").then(setData);
  useEffect(() => {
    void run(load);
  }, []);
  if (!data) return <p>Ожидание данных эксперимента…</p>;
  const panel = {
    client,
    run: async (fn: () => Promise<unknown>, note?: string) => {
      await run(async () => {
        await fn();
        if (note) await load();
      }, note);
    },
  };
  return (
    <div className="workspace">
      <Comparison data={data} {...panel} />
      <Pilot
        data={data}
        ready={Boolean(health?.source.pilot_ready)}
        {...panel}
      />
    </div>
  );
}

function Timer({ seconds }: { seconds: number }) {
  const [end] = useState(() => Date.now() + seconds * 1000);
  const [left, setLeft] = useState(seconds);
  useEffect(() => {
    const tick = setInterval(
      () => setLeft(Math.max(0, Math.ceil((end - Date.now()) / 1000))),
      1000,
    );
    return () => clearInterval(tick);
  }, [end]);
  const minutes = Math.floor(left / 60);
  return (
    <span
      className={"timer" + (left < 120 ? " short" : "")}
      title="Оставшееся время сеанса"
    >
      <Clock3 size={15} />
      <span>Сеанс </span>
      {minutes + ":" + String(left % 60).padStart(2, "0")}
    </span>
  );
}

type OfficeProps = {
  identity: Identity;
  client: DenimClient;
  quit: () => Promise<void>;
  notice?: ReactNode;
};

export function Desk({ identity, client, quit, notice }: OfficeProps) {
  const admin = identity.role === "admin";
  const groups: Group[] = admin
    ? adminMenu
    : [
        [
          roles[identity.role],
          identity.role === "technologist" ? ["catalog", "work"] : ["work"],
        ],
      ];
  const [page, setPage] = useState<Page>(admin ? "home" : "work");
  const [company, setCompany] = useState<Company>();
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState("");
  const [note, setNote] = useState("");
  const [menu, setMenu] = useState(false);
  const [refresh, setRefresh] = useState(0);
  const lock = useRef(false);
  const [dirty, pending] = useState(false);
  const leave = () =>
    !dirty ||
    window.confirm(
      "Есть несохранённые изменения. Покинуть страницу и потерять их?",
    );
  useEffect(() => {
    if (!dirty) return;
    const warn = (event: BeforeUnloadEvent) => {
      event.preventDefault();
      event.returnValue = true;
    };
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, [dirty]);
  const main = useRef<HTMLElement>(null);

  const toggle = useRef<HTMLButtonElement>(null);
  const closeMenu = useRef<HTMLButtonElement>(null);
  const previous = useRef(false);
  useEffect(() => {
    const wide = window.matchMedia("(min-width: 961px)");
    const change = () => {
      if (wide.matches) setMenu(false);
    };
    wide.addEventListener("change", change);
    return () => wide.removeEventListener("change", change);
  }, []);
  useEffect(() => {
    if (menu) closeMenu.current?.focus();
    else if (previous.current && !matchMedia("(min-width: 961px)").matches)
      toggle.current?.focus({ preventScroll: true });
    previous.current = menu;
  }, [menu]);
  async function reload() {
    if (!admin) return;
    const [status, settings, accounts, signals] = await Promise.all([
      client.send<Company["status"]>("/v1/admin/showcase"),
      client.send<Company["settings"]>("/v1/admin"),
      client.send<Company["accounts"]>("/v1/admin/accounts"),
      Promise.allSettled([client.send<Company["health"]>("/v1/admin/health")]),
    ]);
    const result = signals[0];
    setCompany({
      status,
      settings,
      accounts,
      health: result.status === "fulfilled" ? result.value : undefined,
    });
  }
  const run: Task = async (action, message) => {
    if (lock.current) return false;
    lock.current = true;
    setBusy(true);
    setProblem("");
    setNote("");
    try {
      await action();
      if (message) {
        setNote(message);
        try {
          await reload();
        } catch {
          setProblem(
            "Изменение принято. Обновите страницу для проверки результата.",
          );
        }
      }
      return true;
    } catch (error) {
      if (error instanceof ApiError && error.code === "session") {
        try {
          await quit();
        } catch {
          setProblem("Сеанс завершён. Откройте страницу входа снова.");
        }
      } else setProblem(describe(error));
      return false;
    } finally {
      lock.current = false;
      setBusy(false);
    }
  };
  useEffect(() => {
    if (admin) void run(reload);
  }, []);
  useEffect(() => {
    if (!note) return;
    const id = setTimeout(() => setNote(""), 6000);
    return () => clearTimeout(id);
  }, [note]);
  useEffect(() => {
    document.title =
      pages[page][0] +
      " · " +
      (company?.status.draft?.name ?? "Denim Fit Guide");
  }, [company, page]);
  const go: Navigate = (next) => {
    if (busy || (page !== next && !leave())) return;
    setMenu(false);
    setProblem("");
    setNote("");
    if (page !== next) {
      pending(false);
      previous.current = false;
      setPage(next);
      window.scrollTo(0, 0);
      requestAnimationFrame(() => main.current?.focus({ preventScroll: true }));
    }
  };
  async function update() {
    await reload();
    pending(false);
    setRefresh((n) => n + 1);
  }

  function content() {
    if (page === "catalog")
      return (
        <Catalog
          identity={identity}
          client={client}
          run={run}
          busy={busy}
          pending={pending}
          refresh={reload}
          problem={problem}
          design={() => go("appearance")}
        />
      );
    if (page === "work")
      return (
        <div className="workspace">
          <Workspace client={client} />
        </div>
      );
    if (!company)
      return busy ? (
        <p role="status">Загружаем настройки…</p>
      ) : (
        <button className="btn primary" onClick={() => run(reload)}>
          Повторить загрузку
        </button>
      );
    const props = {
      ...company,
      identity,
      client,
      run,
      busy,
      problem,
      pending,
      refresh: reload,
    };
    if (page === "appearance")
      return <Branding {...props} open={() => go("install")} />;
    if (page === "install")
      return (
        <Installation
          {...props}
          edit={() => go("appearance")}
          options={() => go("options")}
        />
      );
    if (page === "home") return <Overview {...props} go={go} />;
    if (page === "team") return <Team {...props} />;
    if (page === "options") return <Preferences {...props} />;
    if (page === "log") return <Journal {...props} />;
    if (page === "analytics") return <Analytics {...props} />;
    return (
      <>
        <div className="page-head">
          <h1>Состояние</h1>
        </div>
        {company.health ? (
          <div className="workspace">
            <HealthPanel data={company.health} />
          </div>
        ) : (
          <Alert>Данные недоступны. Обновите страницу.</Alert>
        )}
      </>
    );
  }
  return (
    <div
      className="desk"
      onKeyDown={(e) => {
        if (e.key === "Escape") setMenu(false);
      }}
    >
      {menu && (
        <button
          className="veil"
          tabIndex={-1}
          aria-label="Закрыть навигацию"
          onClick={() => setMenu(false)}
        />
      )}
      <aside id="rail" className={"rail" + (menu ? " opened" : "")}>
        <div className="line rail-brand">
          <Wordmark />
          <button
            className="mobile icon-btn"
            ref={closeMenu}
            aria-label="Закрыть меню"
            onClick={() => setMenu(false)}
          >
            <X size={20} />
          </button>
        </div>
        <div className="company-id">
          <span>
            {(company?.status.draft?.name ?? identity.shop)
              .slice(0, 1)
              .toUpperCase()}
          </span>
          <div>
            <b>{company?.status.draft?.name ?? identity.shop}</b>
            <small>Код · {identity.shop}</small>
          </div>
        </div>
        <nav aria-label="Разделы кабинета">
          {groups.map(([group, items]) => (
            <div key={group}>
              <p>{group}</p>
              {items.map((key) => {
                const [name, Icon] = pages[key];
                return (
                  <button
                    key={key}
                    aria-current={page === key ? "page" : undefined}
                    onClick={() => go(key)}
                  >
                    <Icon size={19} />
                    {name}
                  </button>
                );
              })}
            </div>
          ))}
        </nav>
        <div className="account">
          <div className="person">
            <span className="avatar">
              {identity.owner.slice(0, 2).toUpperCase()}
            </span>
            <div>
              <b>{identity.owner}</b>
              <small>{roles[identity.role]}</small>
            </div>
          </div>
          <button
            className="icon-btn"
            aria-label="Выйти из кабинета"
            title="Выйти"
            onClick={() => {
              if (leave()) void run(quit);
            }}
          >
            <LogOut size={18} />
          </button>
        </div>
      </aside>
      <div className="body-area" inert={menu}>
        <header className="topline">
          <button
            className="mobile icon-btn"
            ref={toggle}
            aria-label="Открыть меню"
            aria-controls="rail"
            aria-expanded={menu}
            onClick={() => setMenu(true)}
          >
            <Menu size={23} />
          </button>
          <span className="breadcrumb">
            Кабинет <ChevronRight size={15} />
          </span>
          <b>{pages[page][0]}</b>
          <div className="right">
            <Timer seconds={identity.expires_in} />
            <button
              className="icon-btn"
              aria-label="Обновить данные"
              title="Обновить данные"
              disabled={busy}
              onClick={() => {
                if (leave()) void run(update);
              }}
            >
              <RefreshCw className={busy ? "spin" : ""} size={17} />
            </button>
          </div>
        </header>
        <main className="content" ref={main} tabIndex={-1}>
          {notice}
          {problem && (
            <div className="notice-wrap">
              <Alert>{problem}</Alert>
              <button
                className="icon-btn"
                aria-label="Закрыть сообщение"
                onClick={() => setProblem("")}
              >
                <X size={16} />
              </button>
            </div>
          )}
          {note && !problem && (
            <div className="msg good" role="status">
              <Check size={18} />
              {note}
            </div>
          )}
          <div key={page + refresh}>{content()}</div>
        </main>
      </div>
    </div>
  );
}

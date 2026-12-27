import { useEffect, useRef, useState, type FormEvent } from "react";
import {
  ArrowRight,
  ChevronLeft,
  ChevronRight,
  Clock3,
  Layers,
  LoaderCircle,
  PackageOpen,
  RotateCcw,
  Save,
  Search,
  Upload,
} from "lucide-react";
import {
  Alert,
  amount,
  describe,
  Dialog,
  when,
  type Control,
  type Model,
} from "./ui.js";
import { inventoryPath, lengthInCm } from "./columns.js";
import { Wizard } from "./wizard.js";

type Props = Pick<
  Control,
  "identity" | "client" | "run" | "busy" | "pending" | "refresh" | "problem"
> & { design: () => void };
type Browse = Model["Browse"];
type Job = Model["Processing"];
type Query = { search: string; page: number };
const states = {
  active: "В сетке",
  inactive: "Срок истёк или не начался",
  method: "Проверить методику",
  quarantine: "Карантин",
};
const jobs = {
  pending: "В очереди",
  running: "В обработке",
  done: "Обработано",
  failed: "Не удалось загрузить",
};
const start: Query = { search: "", page: 1 };
const saving = (job: Job) => job.state === "pending" || job.state === "running";
function jobMessage(job: Job) {
  if (job.result === "obsolete")
    return "Сетка изменилась во время загрузки. Повторите проверку файла.";
  if (job.result === "invalid")
    return "Проверка отклонила файл. Сверьте строки с требованиями.";
  if (job.state === "failed")
    return "Обработка остановлена. Проверьте очередь и хранилище перед повторной отправкой.";
  if (saving(job))
    return jobs[job.state] + ". Состояние обновится автоматически.";
  return (
    "Загружена сетка " +
    job.result +
    (job.stock_applied == null
      ? "."
      : ". Обновлено остатков · " +
        job.stock_applied +
        ". Сохранено более свежих · " +
        job.stock_kept +
        ".")
  );
}

function History({
  data,
  allow,
  select,
  blocked,
}: {
  data: Browse;
  allow: boolean;
  select: (entry: Model["CatalogEntry"]) => void;
  blocked: boolean;
}) {
  return (
    <div className="two-col">
      <section className="panel">
        <h2>Версии сетки</h2>
        <p>
          Показаны последние 20 публикаций. Возврат к прошлой версии сохраняет
          текущие остатки.
        </p>
        {!data.versions.length && (
          <p className="empty">Сетка ещё не загружена.</p>
        )}
        {data.versions.map((v) => (
          <div className="version-line" key={v.version}>
            <div>
              <b>
                {v.version} · {amount(v.variants)} SKU
              </b>
              <small>{when(v.created_at)}</small>
            </div>
            {v.version === data.version ? (
              <span className="pill green">Активна</span>
            ) : (
              allow && (
                <button
                  className="btn quiet"
                  disabled={blocked || !data.version}
                  onClick={() => select(v)}
                >
                  <RotateCcw size={15} />
                  Вернуть {v.version}
                </button>
              )
            )}
          </div>
        ))}
      </section>
      <section className="panel">
        <h2>История загрузок</h2>
        <p>
          Последние 10 заданий. Повторное применение той же сетки не требует
          новой обработки.
        </p>
        {!data.jobs.length && <p className="empty">Нет заданий.</p>}
        {data.jobs.map((job) => (
          <div className="job-report" key={job.job_id}>
            <div className="line">
              <b>
                № {job.job_id} · {jobs[job.state]}
              </b>
              <span>{when(job.created_at)}</span>
            </div>
            <p>{jobMessage(job)}</p>
            <small>Попыток · {job.attempts}</small>
          </div>
        ))}
      </section>
    </div>
  );
}

function Listing({
  data,
  busy,
  locate,
  query,
  changes,
  edit,
  save,
  open,
  blocked,
}: {
  data: Browse;
  busy: boolean;
  locate: (q: Query) => void;
  query: Query;
  changes: Map<string, string>;
  edit: (c: Map<string, string>) => void;
  save: (e: FormEvent<HTMLFormElement>) => void;
  open: () => void;
  blocked: boolean;
}) {
  const [term, set] = useState(query.search);
  const number = changes.size;
  const pages = Math.max(1, Math.ceil(data.total / 25));
  function update(sku: string, value: string, current: number | null) {
    const patch = new Map(changes);
    if (value === String(current ?? "")) patch.delete(sku);
    else patch.set(sku, value);
    edit(patch);
  }
  if (!data.version)
    return (
      <section className="panel fresh">
        <span className="file-icon">
          <PackageOpen size={29} />
        </span>
        <h2>Добавьте первую сетку</h2>
        <p>
          Загрузите файл с обмерами джинсов и количеством доступных пар.
          Проверьте столбцы и подтвердите результат.
        </p>
        <button className="btn primary" disabled={blocked} onClick={open}>
          <Upload size={17} />
          Выбрать файл
        </button>
      </section>
    );
  return (
    <div className="panel shelf">
      <form
        className="stock-search"
        onSubmit={(e) => {
          e.preventDefault();
          locate({ search: term.trim(), page: 1 });
        }}
      >
        <div className="find-box">
          <Search size={17} />
          <input
            aria-label="Поиск по каталогу"
            placeholder="Артикул, модель, бренд, партия"
            value={term}
            type="search"
            maxLength={100}
            onChange={(e) => set(e.target.value)}
          />
        </div>
        <button className="btn quiet" disabled={busy}>
          Найти
        </button>
        {query.search && (
          <button
            type="button"
            className="btn plain"
            onClick={() => {
              set("");
              locate(start);
            }}
            disabled={busy}
          >
            Сбросить
          </button>
        )}
        <span className="count-items">{amount(data.total)} SKU</span>
      </form>
      {!data.items.length ? (
        <p className="empty">
          Совпадений нет. Измените запрос или сбросьте поиск.
        </p>
      ) : (
        <form onSubmit={save}>
          <div className="stock-grid header-cells">
            <span>Карточка и артикул</span>
            <span>Вариант</span>
            <span>Пояс / шов</span>
            <span>Состояние</span>
            <span>В наличии</span>
          </div>
          {data.items.map((item) => (
            <div key={item.sku} className="stock-grid stock-row">
              <div>
                <b>{item.style_id}</b>
                <small>{item.sku}</small>
              </div>
              <div>
                <b>{item.size}</b>
                <small>
                  {item.brand} · {item.color} · {item.batch}
                </small>
              </div>
              <div>
                <span className="mobile-hint">Пояс / шов</span>
                {lengthInCm(item.waist_mm)} / {lengthInCm(item.inseam_mm)} см
              </div>
              <div>
                <span
                  className={
                    "pill " + (item.state === "active" ? "green" : "amber")
                  }
                >
                  {states[item.state]}
                </span>
              </div>
              <label className="quantity">
                <span className="mobile-hint">В наличии</span>
                <input
                  disabled={busy}
                  type="text"
                  inputMode="numeric"
                  pattern="0|[1-9][0-9]{0,5}|1000000"
                  title="Целое от 0 до 1 000 000"
                  maxLength={7}
                  aria-label={"Остаток " + item.sku}
                  placeholder="Нет данных"
                  required={changes.has(item.sku)}
                  data-edited={changes.has(item.sku)}
                  value={changes.get(item.sku) ?? String(item.quantity ?? "")}
                  onChange={(e) =>
                    update(item.sku, e.target.value, item.quantity)
                  }
                />
                {item.observed_at && <small>{when(item.observed_at)}</small>}
              </label>
            </div>
          ))}
          {!!number && (
            <div className="save-strip" role="group" aria-label="Новые остатки">
              <button className="btn primary" disabled={busy}>
                <Save size={16} />
                Сохранить остатки · {number}
              </button>
              <button
                type="button"
                className="btn plain"
                onClick={() => edit(new Map())}
                disabled={busy}
              >
                Отменить правки
              </button>
            </div>
          )}
        </form>
      )}
      <div className="stock-foot">
        <small>
          Пустое поле означает, что наличие пока не передано. Введите 0, если
          товара нет.
        </small>
        {pages > 1 && (
          <div className="inline-tools">
            <button
              className="icon-btn"
              disabled={busy || query.page <= 1}
              onClick={() => locate({ ...query, page: query.page - 1 })}
              aria-label="Предыдущая страница"
            >
              <ChevronLeft size={17} />
            </button>
            <span>
              {query.page} из {pages}
            </span>
            <button
              className="icon-btn"
              disabled={busy || query.page >= pages}
              onClick={() => locate({ ...query, page: query.page + 1 })}
              aria-label="Следующая страница"
            >
              <ChevronRight size={17} />
            </button>
          </div>
        )}
      </div>
    </div>
  );
}

export function Catalog({
  identity,
  client,
  busy,
  run,
  pending,
  refresh,
  problem,
  design,
}: Props) {
  const [results, setResults] = useState<Browse>();
  const [section, show] = useState<"items" | "history" | "upload">("items");
  const [query, locate] = useState(start);
  const [serial, increment] = useState(0);
  const [loading, setLoading] = useState(true);
  const [fault, setFault] = useState("");
  const [changes, edit] = useState(new Map<string, string>());
  const [previous, select] = useState<Model["CatalogEntry"]>();
  const [submitted, setSubmitted] = useState<Model["Submitted"]>();
  const restart = () => increment((n) => n + 1);
  const admin = identity.role === "admin";
  const waiting = useRef(false);
  const editing = changes.size > 0;
  useEffect(() => {
    if (section === "upload") return;
    pending(editing);
    return () => pending(false);
  }, [editing, section, pending]);
  const ready = useRef(refresh);
  ready.current = refresh;
  useEffect(() => {
    if (section === "upload" || editing) return;
    const controller = new AbortController();
    const { signal } = controller;
    let timer: number | undefined;
    setLoading(true);
    async function read() {
      try {
        const data = await client.send<Browse>(
          inventoryPath +
            "?search=" +
            encodeURIComponent(query.search) +
            "&page=" +
            query.page,
          "GET",
          undefined,
          { signal, timeout: 10000 },
        );
        if (signal.aborted) return;
        setResults(data);
        setFault("");
        if (waiting.current && !data.busy) await ready.current();
        waiting.current = data.busy;
        if (!signal.aborted && data.busy) timer = window.setTimeout(read, 1800);
      } catch (error) {
        if (!signal.aborted) setFault(describe(error));
      } finally {
        if (!signal.aborted) setLoading(false);
      }
    }
    void read();
    return () => {
      controller.abort();
      window.clearTimeout(timer);
    };
  }, [client, query, serial, section, editing]);
  function transition(next: "history" | "items" | "upload", to: Query = query) {
    if (
      editing &&
      !window.confirm("В каталоге есть несохранённые остатки. Отменить правки?")
    )
      return;
    edit(new Map());
    show(next);
    locate(to);
    setSubmitted(undefined);
    window.scrollTo(0, 0);
  }
  async function save(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    if (!results?.version || !editing) return;
    const updates = results.items
      .filter((item) => changes.has(item.sku))
      .map((item) => ({
        sku: item.sku,
        previous: item.observed_at,
        quantity: Number(changes.get(item.sku)),
      }));
    const done = await run(
      () =>
        client.send(inventoryPath + "/stock", "PUT", {
          version: results.version,
          updates,
        }),
      "Остатки обновлены.",
    );
    if (done) {
      edit(new Map());
      restart();
    }
  }
  async function restore() {
    if (!previous || !results?.version) return;
    const done = await run(
      () =>
        client.send(inventoryPath + "/restore", "POST", {
          base: results.version,
          version: previous.version,
        }),
      "Сетка " + previous.version + " снова активна. Остатки сохранены.",
    );
    if (done) {
      select(undefined);
      transition("items", start);
      restart();
    }
  }
  function received(result: Model["Submitted"]) {
    waiting.current = !!result.job_id;
    setSubmitted(result);
    setResults(undefined);
    setLoading(true);
    show("items");
    locate(start);
    window.scrollTo(0, 0);
  }
  const last = results?.jobs.find((job) => job.job_id === submitted?.job_id);
  const job = last ?? results?.jobs.find(saving);
  const blocked =
    busy ||
    loading ||
    !results ||
    results.experiment ||
    results.busy ||
    !!fault;
  if (section === "upload")
    return (
      <Wizard
        run={run}
        client={client}
        pending={pending}
        problem={problem}
        busy={busy}
        submitted={received}
        close={() => {
          show("items");
          window.scrollTo(0, 0);
        }}
      />
    );
  return (
    <>
      <div className="page-head">
        <div>
          <h1>Каталог</h1>
          <p>
            {results?.version
              ? "Сетка " +
                results.version +
                " · обмеры джинсов и текущие остатки."
              : "Размеры, обмеры и наличие по артикулам."}
          </p>
        </div>
        <button
          className="btn primary"
          disabled={blocked}
          onClick={() => transition("upload")}
        >
          <Upload size={17} />
          Загрузить CSV
        </button>
      </div>
      <div className="catalog-bar">
        <div className="inline-tools">
          <button
            className="btn"
            aria-pressed={section === "items"}
            disabled={busy}
            onClick={() => transition("items")}
          >
            <Layers size={17} />
            Товары
          </button>
          <button
            className="btn"
            aria-pressed={section === "history"}
            disabled={busy}
            onClick={() => transition("history")}
          >
            <Clock3 size={17} />
            Версии и задания
          </button>
        </div>
        {admin && results?.version && (
          <button className="link" onClick={design}>
            Проверить виджет <ArrowRight size={16} />
          </button>
        )}
      </div>
      {results?.experiment && (
        <p className="demo-strip">
          Во время эксперимента можно обновлять остатки. Замена сетки
          приостановлена.
        </p>
      )}
      {job && (
        <div
          className={
            "msg " +
            (saving(job)
              ? "progress-note"
              : job.result?.startsWith("c")
                ? "good"
                : "bad")
          }
          role="status"
        >
          {saving(job) && <LoaderCircle className="spin" size={18} />}Задание №{" "}
          {job.job_id}. {jobMessage(job)}
        </div>
      )}
      {submitted?.version && (
        <p className="msg good" role="status">
          Применена имеющаяся сетка {submitted.version}. Дубликат не создан.
        </p>
      )}
      {fault ? (
        <section className="panel">
          <Alert>{fault}</Alert>
          <button className="btn quiet" onClick={restart} disabled={loading}>
            Проверить ещё раз
          </button>
        </section>
      ) : !results || loading ? (
        <p role="status">Загружаем каталог…</p>
      ) : section === "history" ? (
        <History
          data={results}
          blocked={blocked}
          allow={admin}
          select={select}
        />
      ) : (
        <Listing
          data={results}
          key={query.search}
          query={query}
          locate={(q) => transition("items", q)}
          busy={busy || results.busy}
          changes={changes}
          edit={edit}
          save={save}
          open={() => transition("upload")}
          blocked={blocked}
        />
      )}
      {previous && (
        <Dialog
          title={"Вернуть сетку " + previous.version + "?"}
          busy={busy}
          dismiss={() => select(undefined)}
        >
          <div className="stack">
            <p>
              Эта сетка заменит текущую версию {results?.version} во всех
              карточках. В ней {amount(previous.variants)} SKU. Остатки
              останутся текущими. Проверьте сроки обмеров и наличие после
              переключения.
            </p>
            {problem && <Alert>{problem}</Alert>}
            <button
              className="btn primary"
              disabled={blocked}
              onClick={restore}
            >
              Подтвердить возврат
            </button>
          </div>
        </Dialog>
      )}
    </>
  );
}

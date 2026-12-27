import type { components, operations } from "./api.js";
import { useState, useEffect, type FormEvent, type ReactNode } from "react";
import { createRoot } from "react-dom/client";
import { ApiError, type DenimClient } from "./sdk.js";

import {
  Comparison,
  Returns,
  Pilot,
  type Economics,
  type MapReport,
} from "./analytics";

type Models = components["schemas"];
type Pair = Models["SavedPair"];
type Profile = Models["Profile"];
type Quality = Models["Quality"];
type Filters = NonNullable<
  operations["tasks_v1_quality_get"]["parameters"]["query"]
>;
type Health = Models["Health"];
type Settings = Models["Settings"] & { economics?: Economics; health?: Health };
type Run = (operation: () => Promise<unknown>, note?: string) => Promise<void>;
export type Panel = { client: DenimClient; run: Run };
const labels: Record<string, string> = {
  waist: "Пояс",
  hip: "Бёдра",
  inseam: "Шов",
  rise: "Высота",
  straight: "Прямой",
  slim: "Узкий",
  tapered: "Зауженный",
  wide: "Широкий",
  returns: "Проверить размерные возвраты",
  measurements: "Перемерить образец",
  missing: "Добавить замеры",
  unit: "Проверить единицы",
  columns: "Проверить поля",
  invalid_value: "Неверное значение",
  interval: "Проверить даты",
  duplicate: "Дубликат",
  ambiguous_style: "Один артикул относится к разным брендам или цветам",
  style_id: "Проверить код модели",
  cut: "Уточнить крой",
  stretch: "Уточнить растяжимость",
  length: "Проверить длину мерки",
  sku: "Проверить код варианта",
  source: "Указать источник мерки",
  tolerance: "Уточнить допуск",
  empty: "Файл не содержит вариантов",
  file: "Проверить формат или кодировку файла",
  header: "Сверить названия и порядок столбцов",
  missing_key: "Заполнить все части ключа варианта",
  missing_label: "Указать маркировку, бренд, шкалу и регион",
  method: "Уточнить способ измерения",
  technologist: "Технолог",
  admin: "Администратор",
  manager: "Категорийный менеджер",
  analyst: "Аналитик",
  support: "Поддержка",
  pending: "В очереди",
  running: "Проверяется",
  done: "Завершено",
  failed: "Ошибка",
};
function form(e: FormEvent<HTMLFormElement>) {
  e.preventDefault();
  return new FormData(e.currentTarget);
}
function errorText(error: unknown) {
  const statuses: Record<number, string> = {
    401: "Войдите снова.",
    403: "Доступ закрыт. Проверьте согласие или роль.",
    404: "Запись не найдена.",
    409: "Данные изменились. Обновите страницу и повторите.",
    422: "Проверьте заполнение полей.",
    429: "Слишком много запросов. Повторите через минуту.",
  };
  return (
    (error instanceof ApiError && statuses[error.status]) ||
    "Сервис недоступен. Повторите запрос."
  );
}

function Items({ client, run, data }: { data: Profile } & Panel) {
  const [edit, setEdit] = useState<Pair>();
  const [confirm, setConfirm] = useState(false);
  const action = "/v1/profile";
  function submit(e: FormEvent<HTMLFormElement>) {
    const values = form(e);
    const el = e.currentTarget;
    const item = {
      id: edit?.id,
      revision: edit?.revision,
      label: values.get("label"),
      reference: {
        waist_flat_cm: Number(values.get("waist")),
        inseam_cm: Number(values.get("inseam")),
        hip_flat_cm: values.get("hip") ? Number(values.get("hip")) : null,
        rise_cm: values.get("rise") ? Number(values.get("rise")) : null,
        stretch: values.get("stretch") ? Number(values.get("stretch")) : null,
        cut: values.get("cut"),
      },
    };
    void run(async () => {
      await client.send(action + "/items", "PUT", item);
      setEdit(undefined);
      el.reset();
    }, "Эталон сохранён.");
  }
  function consent(e: FormEvent<HTMLFormElement>) {
    const values = form(e);
    void run(
      () =>
        client.send(action + "/consent", "PUT", {
          store: values.has("store"),
          training: values.has("training"),
          history: values.has("history"),
        }),
      "Согласие сохранено.",
    );
  }
  return (
    <>
      <h1>Мои вещи</h1>
      <p>
        Сохранённые мерки появятся в списке эталонов при следующем подборе в
        этом магазине.
      </p>
      <div className="columns">
        <div>
          <section>
            <h2>Эталоны · {data.items.length}</h2>
            {!data.items.length && (
              <p>
                Пока нет сохранённых джинсов. Для подбора на витрине профиль не
                нужен.
              </p>
            )}
            {data.items.map((pair) => (
              <div key={pair.id} className="entry">
                <div>
                  <b>{pair.label}</b>
                  <p>
                    Пояс {pair.waist_mm / 10} см · шов {pair.inseam_mm / 10} см
                  </p>
                </div>
                <button onClick={() => setEdit(pair)}>Исправить</button>
              </div>
            ))}
          </section>
          <section>
            <h2>Мои разрешения</h2>
            <form onSubmit={consent}>
              <label>
                <input
                  type="checkbox"
                  name="store"
                  required
                  defaultChecked={!!data.consent}
                />
                Сохранять мерки в профиле
              </label>
              <label>
                <input
                  type="checkbox"
                  name="history"
                  defaultChecked={data.consent?.history}
                />
                Учитывать мою историю примерок
              </label>
              <label>
                <input
                  type="checkbox"
                  name="training"
                  defaultChecked={data.consent?.training}
                />
                Разрешить обучение на признаках посадки
              </label>
              <button>Сохранить согласие</button>
            </form>
            {data.consent &&
              (confirm ? (
                <div className="entry">
                  <p>Все эталоны и история будут удалены.</p>
                  <button
                    className="danger"
                    onClick={() =>
                      run(
                        () => client.send(action, "DELETE"),
                        "Профиль закрыт, очистка началась.",
                      )
                    }
                  >
                    Подтвердить удаление
                  </button>
                  <button onClick={() => setConfirm(false)}>Отмена</button>
                </div>
              ) : (
                <button className="danger" onClick={() => setConfirm(true)}>
                  Удалить профиль и историю
                </button>
              ))}
          </section>
        </div>
        <section>
          <h2>{edit ? "Исправить мерки" : "Добавить джинсы"}</h2>
          {!data.consent && <p>Сначала разрешите хранение мерок.</p>}
          <form key={edit?.id ?? "add"} onSubmit={submit}>
            <fieldset disabled={!data.consent}>
              <label>
                Название
                <input
                  name="label"
                  placeholder="Например, любимые прямые"
                  maxLength={64}
                  required
                  defaultValue={edit?.label}
                />
              </label>
              <label>
                Крой
                <select name="cut" defaultValue={edit?.cut}>
                  {["straight", "wide", "slim", "tapered"].map((c) => (
                    <option key={c} value={c}>
                      {labels[c]}
                    </option>
                  ))}
                </select>
              </label>
              {(["waist", "inseam", "hip", "rise"] as const).map((z) => (
                <label key={z}>
                  {labels[z]}, см{" "}
                  {z === "hip" || z === "rise" ? "(необязательно)" : ""}
                  <input
                    name={z}
                    type="number"
                    step=".1"
                    min="0.1"
                    max="200"
                    required={z === "waist" || z === "inseam"}
                    defaultValue={
                      edit?.[`${z}_mm`] ? Number(edit[`${z}_mm`]) / 10 : ""
                    }
                  />
                </label>
              ))}
              <label>
                Растяжимость по паспорту ткани, % (если известна)
                <input
                  name="stretch"
                  type="number"
                  step="1"
                  min="0"
                  max="100"
                  defaultValue={edit?.stretch ?? ""}
                />
              </label>
              <button className="solid">Сохранить эталон</button>
              {edit && (
                <button type="button" onClick={() => setEdit(undefined)}>
                  Отмена
                </button>
              )}
            </fieldset>
          </form>
        </section>
      </div>
    </>
  );
}

function QualityPanel({
  client,
  run,
  data,
  filters,
  navigate,
}: {
  data: Quality;
  filters: Filters;
  navigate: (next: Filters) => void;
} & Panel) {
  const [batch, setBatch] = useState("");
  const batches = [...new Set(data.measurements.map((x) => x.batch))];
  const scope = batches.includes(batch) ? batch : batches[0];
  const rows = data.measurements.filter((x) => x.batch === scope);
  const current = rows.find((x) => x.active);
  const [filename, setFilename] = useState("");
  const grouped = new Map<string, Quality["measurements"]>();
  const activeByZone = new Map<string, Quality["measurements"][number]>();
  for (const row of rows) {
    const key = row.version + ":" + row.sku;
    if (!grouped.has(key)) grouped.set(key, []);
    grouped.get(key)!.push(row);
    if (row.active) activeByZone.set(row.sku + ":" + row.zone, row);
  }
  function difference(value: Quality["measurements"][number]) {
    if (value.active) return "база";
    const active = activeByZone.get(value.sku + ":" + value.zone);
    if (!active || active.method !== value.method) return "нет пары";
    const delta = value.mm - active.mm;
    return delta > 0 ? "+" + delta : String(delta);
  }
  function pages(
    key: "issue_page" | "item_page" | "job_page",
    caption: string,
    more?: boolean,
  ) {
    const page = filters[key] ?? 1;
    if (page === 1 && !more) return null;
    return (
      <nav className="entry" aria-label={caption}>
        <button
          disabled={page <= 1}
          onClick={() => navigate({ ...filters, [key]: page - 1 })}
        >
          Назад
        </button>
        <span aria-live="polite">Страница {page}</span>
        <button
          disabled={!more}
          onClick={() => navigate({ ...filters, [key]: page + 1 })}
        >
          Дальше
        </button>
      </nav>
    );
  }
  async function upload(e: FormEvent<HTMLFormElement>) {
    const file = form(e).get("file") as File;
    await run(async () => {
      const r = await fetch(client.base + "/v1/quality/imports", {
        method: "POST",
        body: file,
        headers: {
          "Content-Type": "text/csv",
          Authorization: "Bearer " + client.session.access_token,
        },
        signal: AbortSignal.timeout(8000),
      });
      if (!r.ok) throw new ApiError(r.status);
    }, "Файл поставлен в очередь. Обновите данные после обработки.");
  }
  return (
    <>
      <h1>Контроль замеров</h1>
      <p>Проверьте партию, сравните сетки и подтвердите повторный обмер.</p>
      <form
        className="quality-filter"
        key={JSON.stringify([filters.batch, filters.sku])}
        onSubmit={(e) => {
          const v = form(e);
          navigate({
            batch: String(v.get("batch")).trim() || undefined,
            sku: String(v.get("sku")).trim() || undefined,
          });
        }}
      >
        <label>
          Код партии
          <input
            name="batch"
            maxLength={100}
            defaultValue={filters.batch ?? ""}
            placeholder="B04"
          />
        </label>
        <label>
          SKU для сравнения сеток
          <input
            name="sku"
            maxLength={80}
            defaultValue={filters.sku ?? ""}
            placeholder="B410-30-32"
          />
        </label>
        <button className="solid">Найти</button>
        <button type="reset" onClick={() => navigate({})}>
          Все партии
        </button>
      </form>
      <div className="columns">
        <section>
          <h2>
            Открыто на странице ·{" "}
            {data.issues.filter((i) => !i.resolved_at).length}
          </h2>
          {!data.issues.some((i) => !i.resolved_at) && (
            <p>На этой странице нет открытых заданий.</p>
          )}
          {data.issues
            .filter((i) => !i.resolved_at)
            .map((i) => (
              <article key={i.id}>
                <b>
                  № {i.id} · {i.batch || "Файл"}{" "}
                  {i.row_number ? "· строка " + i.row_number : ""}
                </b>
                <p>{labels[i.problem] ?? i.problem}</p>
                {i.batch && i.batch !== scope && (
                  <button onClick={() => navigate({ batch: i.batch })}>
                    Открыть партию {i.batch}
                  </button>
                )}
                <button
                  onClick={() => {
                    if (window.confirm("Контрольный обмер выполнен?"))
                      void run(
                        () =>
                          client.send(
                            "/v1/quality/tasks/" + i.id + "/verify",
                            "POST",
                            { checked: true, version: current?.version },
                          ),
                        "Обмер подтверждён.",
                      );
                  }}
                  disabled={!current || Boolean(i.batch && i.batch !== scope)}
                >
                  Подтвердить обмер
                </button>
              </article>
            ))}
          <details>
            <summary>Журнал исправлений</summary>
            {data.issues
              .filter((i) => i.resolved_at)
              .map((i) => (
                <p key={i.id}>
                  № {i.id} · {i.batch} · {i.checked_version} ·{" "}
                  {new Date(i.resolved_at!).toLocaleString("ru-RU")}
                </p>
              ))}
          </details>
          {pages("issue_page", "Страницы заданий", data.more_issues)}
        </section>
        <section>
          <h2>Новая сетка</h2>
          <form onSubmit={upload}>
            <label className="upload-field">
              Полный каталог CSV
              <span aria-hidden="true">{filename || "Выбрать файл…"}</span>
              <input
                type="file"
                accept=".csv,text/csv"
                name="file"
                required
                onChange={(e) => setFilename(e.target.files?.[0]?.name ?? "")}
              />
            </label>
            <button className="solid">Загрузить каталог</button>
          </form>
          {data.jobs.map((j) => (
            <p key={j.id}>
              Загрузка № {j.id} · {labels[j.state]} {j.result}
            </p>
          ))}
          {pages("job_page", "Страницы загрузок", data.more_jobs)}
        </section>
      </div>
      <section>
        <h2>Карточка партии</h2>
        {!rows.length && (
          <p role="status">
            Замеров по этому запросу нет. Проверьте код или загрузите сетку.
          </p>
        )}
        {rows.length > 0 && (
          <div className="entry">
            <label>
              Партия
              <select
                aria-label="Партия"
                value={scope}
                onChange={(e) => setBatch(e.target.value)}
              >
                {batches.map((b) => (
                  <option key={b}>{b}</option>
                ))}
              </select>
            </label>
            {current && (
              <button
                onClick={() =>
                  run(
                    () =>
                      client.send("/v1/quality/quarantine", "PUT", {
                        batch: scope,
                        active: !current.blocked,
                      }),
                    "Статус партии изменён.",
                  )
                }
              >
                {current.blocked ? "Вернуть в подбор" : "Исключить из подбора"}
              </button>
            )}
          </div>
        )}
        {rows.length > 0 && (
          <div className="scroll">
            <table className="readings">
              <thead>
                <tr>
                  {[
                    "Сетка",
                    "SKU",
                    "Размер",
                    "Зона",
                    "Мерка, мм",
                    "К действующей, мм",
                    "Допуск, мм",
                    "Источник",
                  ].map((col) => (
                    <th key={col}>{col}</th>
                  ))}
                </tr>
              </thead>
              {[...grouped].map(([key, zones]) => {
                const r = zones[0];
                return (
                  <tbody key={key}>
                    {zones.map((z, index) => (
                      <tr key={z.zone}>
                        {index === 0 && (
                          <>
                            <th rowSpan={zones.length} scope="rowgroup">
                              {r.version} {r.active ? "· действует" : ""}
                            </th>
                            <td rowSpan={zones.length}>
                              <button
                                onClick={() =>
                                  navigate({ batch: r.batch, sku: r.sku })
                                }
                              >
                                {r.sku}
                              </button>
                            </td>
                            <td rowSpan={zones.length}>{r.size}</td>
                          </>
                        )}
                        <td>{labels[z.zone]}</td>
                        <td>{z.mm}</td>
                        <td>{difference(z)}</td>
                        <td>±{z.tolerance}</td>
                        <td>
                          {z.source} ·{" "}
                          {z.method === "flat_v1"
                            ? "изделие"
                            : z.method === "body"
                              ? "тело"
                              : "таблица"}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                );
              })}
            </table>
          </div>
        )}
        {pages("item_page", "Страницы вариантов", data.more_items)}
      </section>
    </>
  );
}

function HealthPanel({ data }: { data: Health }) {
  const { usage, source, queue, model_24h: model, process } = data;
  return (
    <section>
      <h2>Состояние сервисов</h2>
      <p>
        {source.current ? "Сверка актуальна." : "Нужна сверка с магазином."}{" "}
        Последний полный день · {source.last_complete ?? "нет данных"}.
        Расхождение в выдачах за 30 дней · {source.delivery_gap} шт.
      </p>
      <dl>
        {[
          [
            "Очередь",
            queue.pending +
              " ждут · " +
              queue.running +
              " в работе · " +
              queue.failed +
              " с ошибкой",
          ],
          ["Возраст старейшего задания", queue.oldest_seconds + " с"],
          [
            "Модель за сутки",
            model.attempts +
              " запросов · " +
              model.failures +
              " ошибок · " +
              model.timeouts +
              " тайм-аутов",
          ],
          [
            "Время модели, p95",
            model.p95_ms === null
              ? "Нет вызовов"
              : model.p95_ms.toFixed(1) + " мс",
          ],
          [
            "Изменение распределения размеров за неделю",
            data.size_shift === null
              ? "Мало данных"
              : data.size_shift.toLocaleString("ru-RU", {
                  style: "percent",
                  maximumFractionDigits: 2,
                }),
          ],
          [
            "HTTP с запуска процесса",
            (process.requests ?? 0) +
              " запросов · " +
              (process.http_5xx ?? 0) +
              " ошибок сервера · " +
              (process.over_300ms ?? 0) +
              " дольше 300 мс",
          ],
        ].map(([label, value]) => (
          <div key={label} className="entry">
            <dt>{label}</dt>
            <dd>{value}</dd>
          </div>
        ))}
      </dl>
      <h2>Использование за {usage.month.slice(0, 7)}</h2>
      <p>
        Посещения карточек · {usage.visits}. Успешные подборы ·{" "}
        {usage.successful}. Без рекомендации · {usage.refusals}.
      </p>
      <p>
        Выдано {usage.delivered_units} шт. Отменено {usage.cancelled_units} шт.
        Повторы запросов с тем же ключом не добавляют подборов.
      </p>
    </section>
  );
}

function Administration({ client, run, data }: { data: Settings } & Panel) {
  const save = (part: string, body: unknown) =>
    run(
      () => client.send("/v1/admin/" + part, "PUT", body),
      "Настройки сохранены.",
    );
  return (
    <>
      <h1>Управление магазином</h1>
      <p>Изменения вступают в силу после сохранения и попадают в журнал.</p>
      <div className="columns">
        <section>
          <h2>Интеграция</h2>
          <form
            key={data.revision}
            onSubmit={(e) => {
              const values = form(e);
              void save("settings", {
                revision: data.revision,
                enabled: values.has("enabled"),
                integration_enabled: values.has("integration"),
                retention_days: Number(values.get("days")),
              });
            }}
          >
            <label>
              <input
                type="checkbox"
                name="enabled"
                defaultChecked={data.enabled}
              />
              Показывать рекомендации
            </label>
            <label>
              <input
                type="checkbox"
                name="integration"
                defaultChecked={data.integration_enabled}
              />
              Принимать данные от магазина
            </label>
            <label>
              Срок хранения диагностики, дней
              <input
                type="number"
                name="days"
                required
                min={1}
                max={365}
                defaultValue={data.retention_days}
              />
            </label>
            <button className="solid">Сохранить настройки</button>
          </form>
          <h2>Витрины</h2>
          {data.domains.map((d) => (
            <div key={d} className="entry">
              <span>{d}</span>
              {d !== location.origin && (
                <button
                  onClick={() => save("domains", { origin: d, active: false })}
                >
                  Отключить
                </button>
              )}
            </div>
          ))}
          <form
            onSubmit={(e) => {
              const v = form(e);
              void save("domains", { origin: v.get("origin"), active: true });
            }}
          >
            <label>
              Новый домен
              <input
                type="url"
                name="origin"
                placeholder="https://shop.example"
                required
              />
            </label>
            <button>Добавить домен</button>
          </form>
        </section>
        <section>
          <h2>Доступ сотрудников</h2>
          <p>
            Перед первым входом зарегистрируйте второй фактор для кода
            сотрудника.
          </p>
          {data.staff.map((s) => (
            <div className="entry" key={s.owner_id}>
              {s.owner_id} · {labels[s.role]}
              <button
                onClick={() => save("staff", { owner: s.owner_id, role: null })}
              >
                Отозвать
              </button>
            </div>
          ))}
          <form
            onSubmit={(e) => {
              const v = form(e);
              void save("staff", {
                owner: v.get("owner"),
                role: v.get("role"),
              });
            }}
          >
            <label>
              Код сотрудника
              <input name="owner" required maxLength={80} />
            </label>
            <label>
              Роль
              <select name="role">
                {["support", "technologist", "manager", "analyst", "admin"].map(
                  (k) => (
                    <option key={k} value={k}>
                      {labels[k]}
                    </option>
                  ),
                )}
              </select>
            </label>
            <button>Назначить роль</button>
          </form>
        </section>
      </div>
      {data.health ? (
        <HealthPanel data={data.health} />
      ) : (
        <p role="alert">Состояние сервисов недоступно. Повторите обновление.</p>
      )}
      {data.economics ? (
        <Pilot
          client={client}
          run={run}
          data={data.economics}
          ready={Boolean(data.health?.source.pilot_ready)}
        />
      ) : (
        <p role="alert">Данные эксперимента временно недоступны.</p>
      )}
      <section>
        <h2>Журнал изменений</h2>
        {data.audit.length ? (
          data.audit.map((a, i) => (
            <p key={i}>
              {new Date(a.occurred_at).toLocaleString("ru-RU")} · {a.operator} ·{" "}
              {a.action} · {a.target}
            </p>
          ))
        ) : (
          <p>Записей пока нет.</p>
        )}
      </section>
    </>
  );
}

const explanations: Record<string, string> = {
  compare: "Сравнение размеров",
  recommend: "Предложен один размер",
  need_input: "Нужна дополнительная мерка",
  abstain: "Переход к размерной сетке",
  measurements: "По меркам изделия",
  model: "Оценка модели",
  low_confidence: "Для выбора размера недостаточно уверенности",
  no_verified_grid: "Нет проверенных вариантов",
  within_tolerance: "Различия в пределах допуска",
  different_cut: "Разный крой",
  timeout: "Истекло время ожидания модели",
  invalid_batch: "Неполный или некорректный ответ модели",
  model_offline: "Модель недоступна",
  grid_limit: "Слишком много вариантов для модели",
  incompatible: "Версии модели и сервиса несовместимы",
};

function diagnosticValue(field: string, value: string | null) {
  if (!value) return "—";
  if (field === "created_at") return new Date(value).toLocaleString("ru-RU");
  if (
    ["method", "status", "reason", "fallback"].includes(field) &&
    Object.hasOwn(explanations, value)
  )
    return explanations[value] + " (" + value + ")";
  return value;
}

function Lookup({ client, run }: Panel) {
  const [result, setResult] = useState<Models["Diagnostic"]>();
  return (
    <>
      <h1>Диагностика</h1>
      <p>Доступны версии и причина решения. Персональные мерки скрыты.</p>
      <section>
        <form
          onSubmit={(e) => {
            const values = form(e);
            setResult(undefined);
            void run(async () =>
              setResult(
                await client.send<Models["Diagnostic"]>(
                  "/v1/support/" + encodeURIComponent(String(values.get("id"))),
                ),
              ),
            );
          }}
        >
          <label>
            Номер рекомендации
            <input
              name="id"
              placeholder="d_…"
              required
              maxLength={80}
              onChange={() => setResult(undefined)}
            />
          </label>
          <button className="solid">Найти решение</button>
        </form>
        {result && (
          <dl>
            {Object.entries({
              decision_id: "Решение",
              created_at: "Время решения",
              catalog_version: "Сетка",
              policy_version: "Правило",
              model_version: "Модель",
              method: "Метод",
              status: "Результат",
              reason: "Причина",
              fallback: "Резервный режим",
            }).map(([field, title]) => (
              <div className="entry" key={field}>
                <dt>{title}</dt>
                <dd>
                  {diagnosticValue(
                    field,
                    result[field as keyof Models["Diagnostic"]],
                  )}
                </dd>
              </div>
            ))}
          </dl>
        )}
      </section>
    </>
  );
}

function Manager({ client, run, data }: Panel & { data: MapReport }) {
  const [task, setTask] = useState(0);
  const create = (batch: string, problem = "returns") =>
    run(async () => {
      setTask(0);
      const result = await client.send<{ id: number }>(
        "/v1/quality/tasks",
        "POST",
        { batch, problem },
      );
      setTask(result.id);
    });
  return (
    <>
      <h1>Размерные возвраты</h1>
      {task > 0 && (
        <p className="note" role="status">
          Задание № {task} в очереди технолога.
        </p>
      )}
      <Returns data={data} create={create} />
      <section>
        <h2>Задание технологу</h2>
        <form
          onSubmit={(e) => {
            const values = form(e);
            void create(
              String(values.get("batch")),
              String(values.get("problem")),
            );
          }}
        >
          <label>
            Партия
            <input name="batch" placeholder="B04" required />
          </label>
          <label>
            Основание
            <select name="problem">
              {["returns", "measurements", "missing"].map((x) => (
                <option value={x} key={x}>
                  {labels[x]}
                </option>
              ))}
            </select>
          </label>
          <button className="solid">Создать задание</button>
        </form>
      </section>
    </>
  );
}

function Workspace({ client }: { client: DenimClient }) {
  const role = client.session.role;
  const source: Record<string, string> = {
    shopper: "profile",
    technologist: "quality",
    admin: "admin",
    analyst: "analytics",
    manager: "analytics",
  };
  const [data, setData] = useState<unknown>();
  const [note, setNote] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [closed, setClosed] = useState(false);
  const [filters, setFilters] = useState<Filters>({});
  async function reload(next: Filters = filters) {
    if (role === "admin") {
      const current = await client.send<Settings>("/v1/admin");
      const [economics, health] = await Promise.allSettled([
        client.send<Economics>("/v1/analytics"),
        client.send<Health>("/v1/admin/health"),
      ]);
      setData({
        ...current,
        economics:
          economics.status === "fulfilled" ? economics.value : undefined,
        health: health.status === "fulfilled" ? health.value : undefined,
      });
    } else if (role === "technologist") {
      const query = new URLSearchParams();
      for (const [k, v] of Object.entries(next))
        if (v != null) query.set(k, String(v));
      setData(await client.send<Quality>("/v1/quality?" + query));
      setFilters(next);
    } else if (source[role]) setData(await client.send("/v1/" + source[role]));
  }
  const run: Run = async (fn, msg) => {
    setBusy(true);
    setError("");
    setNote("");
    try {
      const res = (await fn()) as { accepted?: boolean } | undefined;
      if (res?.accepted) {
        setData(undefined);
        setClosed(true);
      } else if (msg) await reload();
      setNote(msg ?? "");
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy(false);
    }
  };
  useEffect(() => {
    void run(reload);
  }, []);
  if (closed)
    return (
      <section>
        <h2>{note}</h2>
        <a href="/">Вернуться в магазин</a>
      </section>
    );
  const panel = { run, client };
  let content: ReactNode;
  if (source[role] && !data)
    content = <p>{busy ? "Загрузка…" : "Нет данных для показа."}</p>;
  else if (role === "shopper")
    content = <Items {...panel} data={data as Profile} />;
  else if (role === "technologist")
    content = (
      <QualityPanel
        {...panel}
        data={data as Quality}
        filters={filters}
        navigate={(next) => void run(() => reload(next))}
      />
    );
  else if (role === "admin")
    content = <Administration {...panel} data={data as Settings} />;
  else if (role === "support") content = <Lookup {...panel} />;
  else if (role === "manager")
    content = <Manager {...panel} data={data as MapReport} />;
  else if (role === "analyst")
    content = <Comparison {...panel} data={data as Economics} />;
  else content = <p>Раздел недоступен для этой роли.</p>;
  return (
    <>
      {source[role] && (
        <div className="toolbar">
          <button onClick={() => run(reload)} disabled={busy}>
            Обновить
          </button>
        </div>
      )}
      {error && <p role="alert">{error}</p>}
      {note && (
        <p className="note" role="status">
          {note}
        </p>
      )}
      <fieldset disabled={busy} aria-busy={busy}>
        {content}
      </fieldset>
    </>
  );
}

export function renderPortal(target: HTMLElement, client: DenimClient) {
  const root = createRoot(target);
  root.render(<Workspace client={client} />);
  return () => root.unmount();
}

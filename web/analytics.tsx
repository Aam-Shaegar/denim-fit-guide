import type { components } from "./api";
import type { Panel } from "./portal";
import { ApiError } from "./sdk.js";

type Models = components["schemas"];
export type Economics = Models["Economics"];
export type MapReport = Models["MapReport"];
const reason: Record<string, string> = {
  window: "Набор открыт или прерван",
  delayed: "Сверка с магазином запаздывает",
  pending: "Остались незакрытые позиции",
  volume: "Не набран расчётный объём",
  profit: "Нижняя граница прироста не выше нуля",
  conversion: "Превышено допустимое падение конверсии",
  size: "Нужна проверка размерных возвратов",
  reasons: "Не хватает причин возврата",
};
const money = (x: number | null) =>
  x === null
    ? "—"
    : x.toLocaleString("ru-RU", { maximumFractionDigits: 2 }) + " ₽";
const rate = (x: number | null) =>
  x === null
    ? "—"
    : x.toLocaleString("ru-RU", { style: "percent", maximumFractionDigits: 1 });

export function Comparison({ client, run, data }: { data: Economics } & Panel) {
  const study = data.experiment;
  async function download() {
    const res = await fetch(client.base + "/v1/analytics.csv", {
      headers: { Authorization: "Bearer " + client.session.access_token },
      signal: AbortSignal.timeout(6000),
    });
    if (!res.ok) throw new ApiError(res.status);
    const link = document.createElement("a");
    link.href = URL.createObjectURL(await res.blob());
    link.download = "experiment.csv";
    link.click();
    setTimeout(() => URL.revokeObjectURL(link.href), 3000);
  }
  if (!study)
    return (
      <>
        <h1>Результаты эксперимента</h1>
        <p>Экспериментов пока нет. План создаёт администратор магазина.</p>
      </>
    );
  const { arms, gain, ci, versions } = study;
  const scale = Math.max(
    1,
    ...Object.values(arms).map((a) => Math.abs(a.profit_per_visitor ?? 0)),
  );
  return (
    <>
      <h1>Маржа на посетителя</h1>
      <p>
        {study.code === "pilot-example" ? "Учебные данные · " : ""}
        {study.code} · сетка {versions.catalog} · правило {versions.policy} ·{" "}
        {versions.model ?? "подбор по меркам"}
      </p>
      <section className="economics">
        <div>
          <h2>Прирост после расходов</h2>
          <strong>
            {gain !== null && gain > 0 ? "+" : ""}
            {money(gain)}
          </strong>
          <p>
            {ci
              ? "95 % ДИ от " + money(ci[0]) + " до " + money(ci[1])
              : "Для интервала нужны наблюдения в обеих группах"}
          </p>
        </div>
        <div>
          {["widget", "control"].map((k) => (
            <div key={k} className="metric">
              <span>{k === "widget" ? "С виджетом" : "Контроль"}</span>
              <div className="track" aria-hidden="true">
                <div
                  className={k}
                  style={{
                    width:
                      (Math.abs(arms[k].profit_per_visitor ?? 0) / scale) *
                        100 +
                      "%",
                  }}
                />
              </div>
              <b>{money(arms[k].profit_per_visitor)}</b>
            </div>
          ))}
        </div>
      </section>
      <section>
        <h2>Все назначенные посетители</h2>
        <p>
          План на группу — {study.plan}. В знаменатель входят посетители без
          открытий и заказов.
        </p>
        <div
          className="scroll"
          tabIndex={0}
          role="region"
          aria-label="Сравнение групп"
        >
          <table>
            <thead>
              <tr>
                {["Показатель", "С виджетом", "Контроль"].map((col) => (
                  <th key={col} scope="col">
                    {col}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {(
                [
                  ["Посетители", (a) => a.visitors],
                  ["Открытия", (a) => a.opened],
                  ["Маржа группы", (a) => money(a.margin)],
                  ["Конверсия в покупку", (a) => rate(a.conversion)],
                  ["Доставлено, шт.", (a) => a.delivered],
                  ["Размерные возвраты", (a) => rate(a.size_rate)],
                  [
                    "95 % ДИ возвратов",
                    (a) =>
                      a.delivered ? a.size_ci.map(rate).join(" – ") : "—",
                  ],
                  ["Позиции из заказов нескольких размеров", (a) => a.multiple],
                  ["Возвраты без причины", (a) => rate(a.unknown_rate)],
                ] as [string, (x: Models["Arm"]) => string | number][]
              ).map(([name, value]) => (
                <tr key={name}>
                  <th scope="row">{name}</th>
                  <td>{value(arms.widget)}</td>
                  <td>{value(arms.control)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>
      <section>
        <h2>
          {study.preliminary
            ? "Предварительный расчёт"
            : study.eligible_for_review
              ? "Готово к рассмотрению"
              : "Масштабирование отложено"}
        </h2>
        {study.holds.map((k) => (
          <p key={k}>
            {reason[k] ?? k}
            {k === "pending" ? " · " + study.pending : ""}
          </p>
        ))}
        <p>
          Расширение требует проверки на реальных данных и решения
          ответственного за пилот.
        </p>
        <button
          className="solid"
          disabled={study.preliminary}
          onClick={() => run(download)}
        >
          Скачать агрегаты CSV
        </button>
      </section>
    </>
  );
}

export function Returns({
  data,
  create,
}: {
  data: MapReport;
  create: (batch: string) => void;
}) {
  return (
    <section>
      <h2>Карта по партиям</h2>
      <p>
        Только завершённые выдачи. Интервал 95 % отражает неопределённость доли.
        Сигнал указывает, что её нижняя граница выше доли остальных партий.
      </p>
      {!data.current && (
        <p className="note">Сверка запаздывает. Данные предварительные.</p>
      )}
      {!data.batches.length ? (
        <p>Нет закрытых окон возврата для известных партий.</p>
      ) : (
        <div
          className="scroll"
          tabIndex={0}
          role="region"
          aria-label="Возвраты по партиям"
        >
          <table>
            <thead>
              <tr>
                {[
                  "Бренд и модель",
                  "Партия",
                  "Возвраты / выдачи",
                  "Доля",
                  "95 % ДИ",
                  "Без причины",
                  "Действие",
                ].map((x) => (
                  <th scope="col" key={x}>
                    {x}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {data.batches.map((row) => (
                <tr key={JSON.stringify([row.brand, row.style, row.batch])}>
                  <th scope="row">
                    {row.brand} · {row.style}
                  </th>
                  <td>{row.batch}</td>
                  <td>
                    {row.size_returns} / {row.delivered}
                  </td>
                  <td>
                    <b>{rate(row.rate)}</b>
                    {row.alert && <p className="flag">Проверить</p>}
                  </td>
                  <td>{row.ci.map(rate).join(" – ")}</td>
                  <td>{row.unknown}</td>
                  <td>
                    <button onClick={() => create(row.batch)}>
                      Поручить обмер {row.batch}
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}

export function Pilot({
  client,
  run,
  data,
  ready,
}: { data: Economics; ready: boolean } & Panel) {
  const study = data.experiment;
  return (
    <section>
      <h2>Эксперимент</h2>
      {study?.state === "running" ? (
        <>
          <p>
            {study.code} · план {study.plan} посетителей на группу. Версии
            зафиксированы до окончания набора.
          </p>
          <button
            onClick={() => {
              if (
                window.confirm(
                  "Завершить набор? Расчёт останется предварительным до закрытия возвратов.",
                )
              )
                void run(
                  () =>
                    client.send(
                      "/v1/experiments/" +
                        encodeURIComponent(study.code) +
                        "/stop",
                      "POST",
                    ),
                  "Набор завершён.",
                );
            }}
          >
            Завершить набор
          </button>
        </>
      ) : (
        <details>
          <summary>Спланировать сравнение</summary>
          <p>
            До старта подтвердите разброс и минимальный окупаемый эффект в
            рублях. Публикация новых сеток и смена модели приостановятся на
            время набора.
          </p>
          {!ready && (
            <p>Перед стартом подтвердите выдачи и полноту причин возврата.</p>
          )}
          <form
            onSubmit={(e) => {
              e.preventDefault();
              const v = new FormData(e.currentTarget);
              if (!window.confirm("Зафиксировать версии и начать набор?"))
                return;
              void run(
                () =>
                  client.send("/v1/experiments", "POST", {
                    code: v.get("code"),
                    sd: Number(v.get("sd")),
                    minimum_effect: Number(v.get("effect")),
                    conversion_guard: Number(v.get("guard")) / 100,
                    cost_kopecks: Math.round(Number(v.get("cost")) * 100),
                  }),
                "Эксперимент начат.",
              );
            }}
          >
            <label>
              Код эксперимента
              <input required name="code" pattern={"[a-zA-Z0-9_.\\-]{1,80}"} />
            </label>
            <label>
              Стандартное отклонение маржи, ₽
              <input type="number" step=".01" min=".01" required name="sd" />
            </label>
            <label>
              Минимальный эффект, ₽
              <input
                type="number"
                step=".01"
                min=".01"
                required
                name="effect"
              />
            </label>
            <label>
              Допустимое снижение конверсии, п. п.
              <input
                type="number"
                step=".01"
                min="0"
                max="100"
                required
                name="guard"
              />
            </label>
            <label>
              Расходы на сервис на одного посетителя группы виджета, ₽
              <input type="number" step=".01" min="0" required name="cost" />
            </label>
            <button disabled={!ready}>Начать набор</button>
          </form>
        </details>
      )}
    </section>
  );
}

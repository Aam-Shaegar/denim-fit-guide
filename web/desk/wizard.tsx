import { useEffect, useRef, useState, type FormEvent } from "react";
import {
  ArrowLeft,
  ArrowRight,
  Check,
  ChevronDown,
  Download,
  FileSpreadsheet,
  FileUp,
  Upload,
} from "lucide-react";
import { Alert, amount, type Actions, type Model } from "./ui.js";
import {
  bindings,
  csvTemplate,
  filePayload,
  groups,
  inventoryPath,
  lengthInCm,
  reason,
  type Mapping,
} from "./columns.js";

type Source = { name: string; content: string; info: Model["SheetInfo"] };
type Props = Actions & {
  close: () => void;
  submitted: (item: Model["Submitted"]) => void;
  pending: (v: boolean) => void;
  problem: string;
};
const progress = ["Выбор файла", "Столбцы", "Проверка"];

function ChooseFile({
  load,
  busy,
}: {
  load: (f: File) => void;
  busy: boolean;
}) {
  const field = useRef<HTMLInputElement>(null);
  const [drag, dragging] = useState(false);
  return (
    <div className="two-col load-columns">
      <section className="panel">
        <h2>Выгрузка магазина</h2>
        <p>
          Один файл содержит все варианты джинсов. При публикации он заменит
          текущую сетку целиком.
        </p>
        <input
          type="file"
          ref={field}
          accept=".csv,.tsv,text/csv,text/tab-separated-values"
          hidden
          aria-label="Файл каталога"
          onChange={(e) => {
            const file = e.target.files?.[0];
            e.target.value = "";
            if (file) load(file);
          }}
        />
        <button
          className={"drop-area" + (drag ? " over" : "")}
          disabled={busy}
          onDragOver={(e) => {
            e.preventDefault();
            dragging(true);
          }}
          onDragLeave={() => dragging(false)}
          onDrop={(e) => {
            e.preventDefault();
            dragging(false);
            if (!busy && e.dataTransfer.files[0]) load(e.dataTransfer.files[0]);
          }}
          onClick={() => field.current?.click()}
        >
          <span className="file-icon">
            <FileUp size={28} />
          </span>
          <b>{busy ? "Читаем файл…" : "Выбрать CSV"}</b>
          <span>или перетащить файл сюда</span>
          <small>До 20 000 строк и 3,45 МБ</small>
        </button>
        <p className="drop-note">
          Подойдут UTF-8 и Windows-1251. Для разделения полей используйте точку
          с запятой, запятую или табуляцию.
        </p>
      </section>
      <section className="panel">
        <h2>Подготовьте данные</h2>
        <ol className="guide-list">
          <li>
            Одна строка соответствует одному SKU. В одной карточке укажите один
            бренд и цвет.
          </li>
          <li>
            Внесите замеры разложенных джинсов. Укажите актуальные партии и
            даты.
          </li>
          <li>Уберите сведения о клиентах, заказах, ценах и лишние столбцы.</li>
        </ol>
        <div className="inline-tools">
          <button className="btn quiet" onClick={() => csvTemplate(false)}>
            <Download size={16} />
            Пустой шаблон
          </button>
          <button className="btn plain" onClick={() => csvTemplate(true)}>
            <FileSpreadsheet size={16} />
            Учебный пример
          </button>
        </div>
        <p className="drop-note">
          Пример содержит две вымышленные строки. Замените их перед рабочей
          загрузкой.
        </p>
      </section>
    </div>
  );
}

function Match({
  source,
  mapping,
  setMapping,
  next,
  busy,
}: {
  source: Source;
  mapping: Mapping;
  setMapping: (value: Mapping) => void;
  next: () => void;
  busy: boolean;
}) {
  const { headers, examples, reused } = source.info;
  const { duplicates, invalid } = bindings(mapping);
  const [expanded] = useState(() =>
    groups.filter(
      (group, i) => i === 0 || group.fields.some((f) => invalid.includes(f)),
    ),
  );
  function alter(key: string, value: string) {
    const columns = { ...mapping.columns };
    const constants = { ...mapping.constants };
    delete columns[key];
    delete constants[key];
    if (value === "common") constants[key] = "";
    else if (value !== "") columns[key] = headers[Number(value)];
    setMapping({ columns, constants });
  }
  return (
    <section className="panel match-box">
      <div className="line">
        <h2>Сопоставление столбцов</h2>
        <span className={"pill " + (invalid.length ? "amber" : "green")}>
          {invalid.length ? "Уточнить · " + invalid.length : "Всё заполнено"}
        </span>
      </div>
      <p>
        {reused
          ? "Применены сохранённые настройки. Сверьте общие значения и первые строки."
          : "Столбцы определены по заголовкам. Проверьте соответствие и задайте недостающие значения."}
      </p>
      <fieldset disabled={busy}>
        {groups.map((group) => (
          <details key={group.label} open={expanded.includes(group)}>
            <summary>
              <b>{group.label}</b>
              <small>
                {
                  group.fields.filter(
                    (f) => mapping.columns[f.key] || mapping.constants[f.key],
                  ).length
                }{" "}
                из {group.fields.length}
              </small>
              <ChevronDown size={18} />
            </summary>
            {group.fields.map((f) => {
              const col = mapping.columns[f.key];
              const index = col ? headers.indexOf(col) : -1;
              const shared = Object.hasOwn(mapping.constants, f.key);
              const props = {
                value: mapping.constants[f.key] ?? "",
                "aria-label": "Общее значение · " + f.label,
                onChange: (e: { target: { value: string } }) =>
                  setMapping({
                    ...mapping,
                    constants: {
                      ...mapping.constants,
                      [f.key]: e.target.value,
                    },
                  }),
              };
              return (
                <div
                  key={f.key}
                  className={"binding" + (invalid.includes(f) ? " needs" : "")}
                >
                  <div className="binding-head">
                    <b>
                      {f.label}
                      {f.optional && <small> · необязательно</small>}
                    </b>
                    <small>{f.help}</small>
                  </div>
                  <select
                    aria-label={"Столбец · " + f.label}
                    value={
                      shared ? "common" : index === -1 ? "" : String(index)
                    }
                    onChange={(e) => alter(f.key, e.target.value)}
                  >
                    <option value="">
                      {f.optional ? "Пропустить" : "Выберите столбец"}
                    </option>
                    {!f.onlyColumn && (
                      <option value="common">Задать для всех строк</option>
                    )}
                    <optgroup label="Столбцы файла">
                      {headers.map((header, i) => (
                        <option key={header} value={i}>
                          {header}
                        </option>
                      ))}
                    </optgroup>
                  </select>
                  {shared ? (
                    f.options ? (
                      <select {...props}>
                        <option value="">Выберите значение</option>
                        {f.options.map(([value, label]) => (
                          <option key={value} value={value}>
                            {label}
                          </option>
                        ))}
                      </select>
                    ) : (
                      <input
                        {...props}
                        type={f.key.startsWith("valid_") ? "date" : "text"}
                        maxLength={100}
                        placeholder="Для всех строк"
                      />
                    )
                  ) : (
                    <small className="source-examples">
                      {index === -1
                        ? f.optional
                          ? "Пропущено"
                          : "Нужен источник"
                        : duplicates.has(col)
                          ? "Этот столбец уже выбран"
                          : examples
                              .map((row) => row[index] || "—")
                              .join(" · ")}
                    </small>
                  )}
                </div>
              );
            })}
          </details>
        ))}
      </fieldset>
      <div className="wizard-end">
        <div>
          {invalid.length ? (
            <span>
              Проверьте поля · {invalid.map((f) => f.label).join(", ")}
            </span>
          ) : (
            <span>Выбранные соответствия сохранятся после подтверждения.</span>
          )}
        </div>
        <button
          className="btn primary"
          disabled={!!invalid.length || busy}
          onClick={next}
        >
          Проверить файл <ArrowRight size={17} />
        </button>
      </div>
    </section>
  );
}

function Review({
  data,
  submit,
  busy,
  back,
}: {
  data: Model["SheetReview"];
  submit: (remove: boolean) => void;
  busy: boolean;
  back: () => void;
}) {
  const { errors, issues, sample, changes } = data;
  const [confirmed, confirm] = useState(false);
  if (errors || !changes)
    return (
      <section className="panel review-box">
        <div className="line">
          <h2>Нужно исправить</h2>
          <span className="pill amber">Ошибок · {amount(errors)}</span>
        </div>
        <p>
          Текущий каталог не изменился. Исправьте столбцы или выберите
          обновлённый файл. Заголовок считается первой записью.
        </p>
        <button className="btn quiet" onClick={back}>
          <ArrowLeft size={16} />
          Вернуться к столбцам
        </button>
        <div className="issue-board">
          {issues.map((item, i) => (
            <div className="import-issue" key={i}>
              <b>Строка {item.number}</b>
              <span>
                {reason(item.reason)}
                {item.batch && <small> · Партия {item.batch}</small>}
              </span>
            </div>
          ))}
        </div>
        {errors > issues.length && (
          <p>
            Показаны первые {issues.length} ошибок. Исправьте их и повторите
            проверку.
          </p>
        )}
      </section>
    );
  const cards = [
    ["Новых SKU", changes.added],
    ["Сохранится", changes.retained],
    ["Исчезнет", changes.removed],
    ["Остатков из файла", changes.stock_updates],
  ] as const;
  const send = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    submit(confirmed);
  };
  return (
    <>
      <div className="stats import-stats">
        {cards.map(([label, count]) => (
          <article key={label}>
            <span>{label}</span>
            <strong>{amount(count)}</strong>
          </article>
        ))}
      </div>
      <section className="panel review-box">
        <div className="line">
          <h2>Первые варианты</h2>
          <span className="pill green">Ошибок нет</span>
        </div>
        <p>
          Сверьте {sample.length === 1 ? "пример" : "примеры"} после пересчёта
          длин в сантиметры. Прочерк в наличии сохраняет прежний остаток.
        </p>
        <div className="review-sample">
          {sample.map((row) => (
            <div key={row.sku}>
              <div>
                <b>{row.sku}</b>
                <small>
                  {row.brand} · {row.style_id}
                </small>
              </div>
              <span>{row.size}</span>
              <span>
                Пояс {lengthInCm(row.waist_mm)} см
                <br />
                Шов {lengthInCm(row.inseam_mm)} см
              </span>
              <span>Остаток · {row.quantity ?? "—"}</span>
            </div>
          ))}
        </div>
        <button className="link" onClick={back} disabled={busy}>
          <ArrowLeft size={16} />
          Вернуться к столбцам
        </button>
      </section>
      <form className="panel stack" onSubmit={send}>
        <h2>Подтверждение</h2>
        <p>
          {changes.existing_version
            ? "Обмеры совпали с версией " +
              changes.existing_version +
              ". Она станет активной сразу."
            : "Новая сетка станет активной после успешной обработки."}{" "}
          {changes.base_version
            ? "Сейчас активна " + changes.base_version + "."
            : "Это первая загрузка."}{" "}
          {changes.stock_updates
            ? "Остатки из файла считаются актуальными на момент подтверждения."
            : "Для новых SKU без наличия выбор размера будет недоступен."}
        </p>
        {!!changes.removed && (
          <>
            <Alert>
              Из действующей сетки исчезнет {amount(changes.removed)} SKU.{" "}
              {changes.removed_sample.join(", ")}
              {changes.removed > changes.removed_sample.length ? "…" : ""}
            </Alert>
            <label className="tick-row">
              <input
                required
                type="checkbox"
                checked={confirmed}
                onChange={(e) => confirm(e.target.checked)}
              />
              Подтверждаю замену сетки и исключение отсутствующих SKU
            </label>
          </>
        )}
        <button
          className="btn primary"
          disabled={busy || (!!changes.removed && !confirmed)}
        >
          <Upload size={16} />
          Применить каталог
        </button>
      </form>
    </>
  );
}

export function Wizard({
  close,
  run,
  client,
  busy,
  pending,
  submitted,
  problem,
}: Props) {
  const [source, setSource] = useState<Source>();
  const [mapping, setMapping] = useState<Mapping>();
  const [review, setReview] = useState<Model["SheetReview"]>();
  const active = review ? 2 : source ? 1 : 0;
  useEffect(() => {
    pending(Boolean(source));
    return () => pending(false);
  }, [source, pending]);
  const top = useRef<HTMLHeadingElement>(null);
  useEffect(() => {
    window.scrollTo(0, 0);
    top.current?.focus({ preventScroll: true });
  }, [active]);
  async function load(file: File) {
    await run(async () => {
      const content = await filePayload(file);
      const info = await client.send<Model["SheetInfo"]>(
        inventoryPath + "/columns",
        "POST",
        { content },
        { timeout: 20000 },
      );
      setSource({ name: file.name, content, info });
      setMapping(info.mapping);
    });
  }
  async function verify() {
    if (!source || !mapping) return;
    const constants = Object.fromEntries(
      Object.entries(mapping.constants).map(([k, v]) => [k, v.trim()]),
    );
    const clean = { columns: mapping.columns, constants };
    await run(async () => {
      const data = await client.send<Model["SheetReview"]>(
        inventoryPath + "/preview",
        "POST",
        { content: source.content, mapping: clean },
        { timeout: 45000 },
      );
      setMapping(clean);
      setReview(data);
    });
  }
  async function submit(replace: boolean) {
    if (!source || !mapping || !review?.changes) return;
    const payload = {
      content: source.content,
      mapping,
      receipt: review.changes.receipt,
      replace,
    };
    await run(async () => {
      const result = await client.send<Model["Submitted"]>(
        inventoryPath + "/import",
        "POST",
        payload,
        { timeout: 60000 },
      );
      submitted(result);
    }, "Каталог принят. Сверьте результат обработки.");
  }
  return (
    <>
      <div className="page-head">
        <div>
          <h1 ref={top} tabIndex={-1}>
            Загрузка каталога
          </h1>
          <p>Обмеры и остатки · полный снимок</p>
        </div>
        <button
          className="btn quiet"
          disabled={busy}
          onClick={() => {
            if (
              !source ||
              window.confirm("Закрыть загрузку и сбросить сопоставление?")
            )
              close();
          }}
        >
          Отменить загрузку
        </button>
      </div>
      <ol className="load-steps">
        {progress.map((label, i) => (
          <li
            className={i <= active ? "set" : ""}
            key={label}
            aria-current={i === active ? "step" : undefined}
          >
            <span>{i < active ? <Check size={16} /> : i + 1}</span>
            {label}
          </li>
        ))}
      </ol>
      {source && (
        <div className="panel source-line">
          <FileSpreadsheet size={21} />
          <div>
            <b>{source.name}</b>
            <small>
              {source.info.encoding} · строк {amount(source.info.count)} ·
              столбцов {source.info.headers.length} ·{" "}
              {source.info.delimiter === ";"
                ? "точка с запятой"
                : source.info.delimiter === ","
                  ? "запятая"
                  : "табуляция"}
            </small>
          </div>
          <button
            className="btn quiet"
            disabled={busy}
            onClick={() => {
              setReview(undefined);
              setSource(undefined);
              setMapping(undefined);
            }}
          >
            Другой файл
          </button>
        </div>
      )}
      {!source ? (
        <ChooseFile load={load} busy={busy} />
      ) : review ? (
        <Review
          data={review}
          busy={busy}
          submit={submit}
          back={() => setReview(undefined)}
        />
      ) : (
        mapping && (
          <Match
            source={source}
            mapping={mapping}
            setMapping={setMapping}
            next={verify}
            busy={busy}
          />
        )
      )}
      {problem && review && (
        <p className="drop-note">
          Если ответ потерялся, сначала откройте историю загрузок и проверьте
          состояние каталога.
        </p>
      )}
    </>
  );
}

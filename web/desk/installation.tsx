import { useState, type FormEvent } from "react";
import {
  ArrowRight,
  CheckCircle2,
  Braces,
  Radio,
  Pause,
  Play,
  RotateCcw,
  Upload,
} from "lucide-react";
import {
  Alert,
  CopyText,
  Dialog,
  InputError,
  when,
  type Model,
  type Status,
  type Control,
} from "./ui.js";
import { equivalent, identifier } from "./theme.js";

type Choice = Model["Deployment"]["action"];
type Connect = Control & { edit: () => void; options: () => void };
const title: Record<Choice, string> = {
  publish: "Опубликовать",
  pause: "Приостановить",
  resume: "Возобновить",
  rollback: "Вернуть предыдущую версию",
};
const notice: Record<Choice, string> = {
  publish: "Оформление опубликовано. Проверьте карточку товара.",
  pause: "Показ приостановлен. Встроенный виджет больше не выдаёт варианты.",
  resume: "Показ возобновлён. Откройте карточку заново.",
  rollback: "Предыдущее оформление возвращено. Черновик сохранён.",
};
export const showing = (status: Status) =>
  Boolean(
    status.live &&
    status.enabled &&
    status.visible &&
    !status.experiment &&
    status.domains.length &&
    status.origin &&
    status.inventory.styles,
  );
const valid = (value: string) => /^[a-zA-Z0-9._:-]{1,120}$/.test(value);

const activity = {
  idle: "Нет сеанса",
  opened: "Виджет открыт",
  compared: "Сравнение выполнено",
};

function Sites({
  status,
  client,
  run,
  options,
  busy,
  style,
}: Pick<Connect, "status" | "client" | "run" | "options" | "busy"> & {
  style: string;
}) {
  const [report, setReport] = useState<{
    sites: Model["ConnectionReport"]["sites"];
    checked: string;
  }>();
  const [waiting, wait] = useState(false);
  async function check() {
    wait(true);
    setReport(undefined);
    try {
      await run(async () => {
        const data = await client.send<Model["ConnectionReport"]>(
          "/v1/admin/showcase/connections?style_id=" +
            encodeURIComponent(style),
        );
        if (
          data.revision !== status.revision ||
          data.settings_revision !== status.settings_revision ||
          data.catalog_version !== status.catalog_version
        )
          throw new InputError(
            "Настройки или каталог изменились. Обновите страницу и повторите проверку.",
          );
        setReport({
          sites: data.sites,
          checked: new Date().toLocaleTimeString("ru-RU"),
        });
      });
    } finally {
      wait(false);
    }
  }
  return (
    <section className="panel check-sites">
      <div className="line">
        <h2>Сайты магазина</h2>
        <span className="pill">{status.domains.length}</span>
      </div>
      {status.domains.length ? (
        <div role="status">
          {status.domains.map((site) => {
            const result = report?.sites[site];
            return (
              <div key={site} className="site">
                <span>{site}</span>
                {result && (
                  <span
                    className={
                      "pill " +
                      (result === "compared"
                        ? "green"
                        : result === "opened"
                          ? "amber"
                          : "")
                    }
                  >
                    {activity[result]}
                  </span>
                )}
              </div>
            );
          })}
          {report && (
            <p className="muted">
              Проверено в {report.checked} · {style}
            </p>
          )}
        </div>
      ) : (
        <p>
          Подключите сначала тестовый сайт. Адрес кабинета для показа не
          подходит.
        </p>
      )}
      {showing(status) && (
        <div className="connection-guide">
          {identifier.test(style) ? (
            <p>
              Откройте карточку <strong>{style}</strong> на сайте и сравните
              размеры. Оставьте вкладку открытой. Проверка учитывает активные
              сеансы до 15 минут.
            </p>
          ) : (
            <p>В разделе «Код для карточки» укажите код модели из каталога.</p>
          )}
          <button
            type="button"
            className="btn quiet"
            onClick={check}
            disabled={busy || !identifier.test(style)}
          >
            <Radio size={17} />
            {waiting ? "Проверяем…" : "Проверить подключение"}
          </button>
          {report && (
            <small>
              {Object.values(report.sites).includes("compared")
                ? "Проверьте, что при выборе размера в корзину попадает нужный SKU."
                : Object.values(report.sites).includes("opened")
                  ? "Карточка запросила виджет. Выполните сравнение на витрине и повторите проверку."
                  : "Сверьте код модели, адрес сайта и разрешения на загрузку скрипта. После публикации обновите карточку."}
            </small>
          )}
        </div>
      )}
      <button className="link" onClick={options}>
        Настроить сайты <ArrowRight size={16} />
      </button>
    </section>
  );
}

function Snippet({
  status,
  style,
  setStyle,
}: {
  status: Status;
  style: string;
  setStyle: (next: string) => void;
}) {
  const [control, setControl] = useState("size");
  const [target, setTarget] = useState("");
  const [external, setExternal] = useState(false);
  const usable =
    status.origin &&
    identifier.test(style) &&
    (external || valid(control)) &&
    (!target || (valid(target) && (external || target !== control)));
  const code = usable
    ? [
        "<script async",
        '  src="' + status.origin + '/public/embed.js"',
        '  data-style="' + style + '"',
        ...(external ? [] : ['  data-select="' + control + '"']),
        ...(target ? ['  data-target="' + target + '"'] : []),
      ].join("\n") + "></script>"
    : "";
  return (
    <section className="panel snippet">
      <div className="line">
        <h2>Код для карточки</h2>
        <Braces size={21} />
      </div>
      <p>
        Поставьте скрипт рядом со штатным выбором размера. Для каждой модели
        подставляйте её код из каталога.
      </p>
      <div className="stack">
        <label>
          Код карточки из каталога
          <input
            maxLength={80}
            spellCheck={false}
            value={style}
            onChange={(e) => setStyle(e.target.value.trim())}
            placeholder="style_id"
          />
        </label>
        <label>
          Способ выбора
          <select
            value={external ? "handler" : "form"}
            onChange={(e) => setExternal(e.target.value === "handler")}
          >
            <option value="form">Список или радиокнопки</option>
            <option value="handler">Свой обработчик событий</option>
          </select>
        </label>
        {external ? (
          <p>
            Обработайте событие <code>denim:select</code> на странице магазина.
            Найдите вариант по <code>event.detail.sku</code> и вызовите{" "}
            <code>event.preventDefault()</code> после успешного выбора. Для
            ручного выбора слушайте <code>denim:manual</code>.
          </p>
        ) : (
          <label>
            ID списка или группы вариантов
            <input
              value={control}
              maxLength={120}
              spellCheck={false}
              placeholder="size"
              onChange={(e) => setControl(e.target.value.trim())}
            />
            <small>
              Без #. Укажите код SKU в значении варианта или в data-sku.
            </small>
          </label>
        )}
        <details>
          <summary>Показать в отдельном блоке</summary>
          <label>
            ID контейнера на странице
            <input
              value={target}
              maxLength={120}
              spellCheck={false}
              onChange={(e) => setTarget(e.target.value.trim())}
              placeholder="Необязательно"
            />
          </label>
        </details>
        {code ? (
          <>
            <label>
              Готовый код
              <textarea
                className="source-code"
                readOnly
                rows={target ? 6 : 5}
                value={code}
                onFocus={(e) => e.target.select()}
              />
            </label>
            <CopyText value={code} label="Скопировать код" />
          </>
        ) : (
          <Alert>
            {!status.origin
              ? "Оператору нужно назначить адрес кабинета."
              : !identifier.test(style)
                ? "Укажите код карточки латиницей. Допустимы цифры, дефис, точка и подчёркивание."
                : "Для списка и контейнера нужны разные ID без пробелов и #."}
          </Alert>
        )}
        <details>
          <summary>Как проверить установку</summary>
          <ol className="guide-list">
            <li>
              Добавьте тестовый домен. Разрешите загрузку скрипта и запросы к
              адресу кабинета в политике безопасности вашего сайта.
            </li>
            <li>
              Опубликуйте оформление и откройте тестовую карточку в новом окне.
              Сравните результаты с исходными обмерами.
            </li>
            <li>
              Выберите размер. Убедитесь, что артикул совпал с выбранным на
              витрине. Попробуйте товар без остатков.
            </li>
            <li>
              Приостановите виджет и проверьте ручной выбор и корзину.
              Возобновите показ после проверки.
            </li>
          </ol>
        </details>
      </div>
    </section>
  );
}

export function Installation({
  status,
  run,
  client,
  problem,
  busy,
  edit,
  options,
}: Connect) {
  const [style, setStyle] = useState(
    status.tested_style ?? status.inventory.example ?? "",
  );
  const [choice, choose] = useState<Choice>();
  const live = showing(status);
  const revision = status.revision;
  const snapshot = status.draft;
  const changed = !!snapshot && !equivalent(snapshot, status.live);
  const allowed = Boolean(
    status.origin &&
    status.domains.length &&
    !status.experiment &&
    status.inventory.styles,
  );
  const enabling = !status.enabled && choice !== "pause";
  const checks = [
    [Boolean(snapshot), "Сохранить оформление", edit],
    [Boolean(status.domains.length), "Указать сайт магазина", options],
    [status.verified, "Проверить черновик на товаре", edit],
  ] as const;
  const explain: Record<Choice, string> = {
    publish:
      "Новое оформление появится на всех подключённых сайтах. Настройки модели и серверной интеграции останутся прежними.",
    pause:
      "Сравнение через встроенный скрипт станет недоступно. Штатный выбор размера и полная серверная интеграция не изменятся.",
    resume:
      "Вернётся последнее опубликованное оформление. Черновик останется без изменений.",
    rollback:
      "На подключённых сайтах появится предыдущая публикация. Каталог и черновик останутся прежними.",
  };
  async function send(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    if (!choice) return;
    const body: Model["Deployment"] = {
      revision,
      settings_revision: status.settings_revision,
      action: choice,
      enable: enabling && new FormData(e.currentTarget).has("enable"),
    };
    const success = await run(
      () => client.send("/v1/admin/showcase/deploy", "POST", body),
      notice[choice],
    );
    if (success) choose(undefined);
  }
  return (
    <>
      <div className="page-head">
        <div>
          <h1>Подключение</h1>
          <p>
            Сравнение по меркам на ваших сайтах без профиля покупателя и
            серверного ключа.
          </p>
        </div>
      </div>
      <div className="two-col">
        <div>
          <section className="panel">
            <div className="line">
              <h2>Показ виджета</h2>
              <span className={"pill " + (live ? "green" : "amber")}>
                {live
                  ? "Разрешён"
                  : status.visible
                    ? "Недоступен"
                    : status.live
                      ? "На паузе"
                      : "Не опубликован"}
              </span>
            </div>
            {status.live ? (
              <p>
                {status.live.name} · {status.live.headline}
                <br />
                {status.published_at ? when(status.published_at) : ""}
              </p>
            ) : (
              <p>
                Проверьте все шаги и подтвердите публикацию на сайте магазина.
              </p>
            )}
            {checks.map(([ok, text, go]) => (
              <button key={text} className="route-row" onClick={go}>
                {ok ? (
                  <CheckCircle2
                    size={18}
                    className="positive"
                    aria-label="Готово"
                  />
                ) : (
                  <span className="step-dot" />
                )}
                <span>{text}</span>
                <ArrowRight size={16} />
              </button>
            ))}
            {status.experiment && (
              <Alert>
                Идёт набор в эксперимент. Гостевой виджет отключён до его
                завершения.
              </Alert>
            )}
            {!status.enabled && (
              <p className="muted launch-info">
                Общий подбор выключен. Для запуска понадобится отдельное
                подтверждение.
              </p>
            )}
            {snapshot && changed && (
              <p className="muted launch-info">
                К публикации · {snapshot.name} — {snapshot.headline}
              </p>
            )}
            <div className="inline-tools publish-actions">
              {(!status.live || changed) && (
                <button
                  className="btn primary"
                  disabled={!allowed || !status.verified || busy}
                  onClick={() => choose("publish")}
                >
                  <Upload size={17} />
                  Опубликовать
                </button>
              )}
              {status.live && (!status.visible || !status.enabled) && (
                <button
                  className="btn quiet"
                  disabled={!allowed || busy}
                  onClick={() => choose("resume")}
                >
                  <Play size={16} />
                  Возобновить
                </button>
              )}
              {status.visible && (
                <button
                  className="btn quiet"
                  disabled={busy}
                  onClick={() => choose("pause")}
                >
                  <Pause size={16} />
                  Приостановить
                </button>
              )}
              {status.previous && (
                <button
                  className="btn plain"
                  disabled={!allowed || busy}
                  onClick={() => choose("rollback")}
                >
                  <RotateCcw size={16} />
                  Вернуть предыдущую версию
                </button>
              )}
            </div>
          </section>
          <Sites
            key={JSON.stringify([
              style,
              revision,
              status.settings_revision,
              status.catalog_version,
              live,
            ])}
            status={status}
            style={style}
            client={client}
            run={run}
            options={options}
            busy={busy}
          />
          <section className="panel">
            <h2>Расширенные возможности</h2>
            <p>
              Данные о заказах и возвратах, эксперименты и персонализацию
              подключают отдельно через серверный API. Гостевая вставка
              сравнивает только мерки.
            </p>
          </section>
        </div>
        <Snippet status={status} style={style} setStyle={setStyle} />
      </div>
      {choice && (
        <Dialog
          title={title[choice] + "?"}
          dismiss={() => choose(undefined)}
          busy={busy}
        >
          <form className="stack" onSubmit={send}>
            <p>{explain[choice]}</p>
            {choice === "rollback" && (
              <p>
                {status.previous?.name} · {status.previous?.headline}
              </p>
            )}
            {choice !== "pause" && <p>Сайты · {status.domains.join(", ")}</p>}
            {enabling && (
              <label className="tick-row">
                <input type="checkbox" required name="enable" />
                Включить общий подбор для магазина
              </label>
            )}
            {problem && <Alert>{problem}</Alert>}
            <button
              className={"btn " + (choice === "pause" ? "danger" : "primary")}
              disabled={busy}
            >
              {title[choice]}
            </button>
          </form>
        </Dialog>
      )}
    </>
  );
}

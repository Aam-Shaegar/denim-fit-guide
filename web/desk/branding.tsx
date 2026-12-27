import { useEffect, useRef, useState, type FormEvent } from "react";
import { createPortal } from "react-dom";
import {
  ArrowRight,
  Check,
  CheckCircle2,
  Download,
  ImagePlus,
  Monitor,
  Save,
  Smartphone,
  Trash2,
  Upload,
} from "lucide-react";
import { surface, Widget } from "../comparison.js";
import type { Shop } from "../sdk.js";
import type { Theme } from "../brand.js";
import {
  Alert,
  InputError,
  describe,
  type Control,
  type Model,
  type Status,
} from "./ui.js";
import {
  checked,
  equivalent,
  exportTheme,
  hex,
  identifier,
  initial,
  picture,
  link,
  restore,
} from "./theme.js";

const route = "/v1/admin/showcase";
const palette = [
  "#214CA9",
  "#1E2A3A",
  "#12634E",
  "#7F3E61",
  "#C85A29",
  "#DDB571",
];

type Studio = Control & { open: () => void };

function Preview({
  status,
  theme,
  ready,
  open,
  client,
  run,
  refresh,
}: Studio & { theme: Theme; ready: boolean }) {
  const panel = useRef<HTMLDivElement>(null);
  const [canvas, setCanvas] = useState<HTMLElement>();
  const [phone, setPhone] = useState(false);
  const [style, setStyle] = useState(
    status.tested_style ?? status.inventory.example ?? "",
  );
  const [feedback, setFeedback] = useState("");
  const [error, setError] = useState("");
  const available = useRef<string[]>([]);
  useEffect(() => {
    setCanvas(surface(panel.current!));
  }, []);
  useEffect(() => {
    setFeedback("");
    setError("");
  }, [style, ready, status.revision]);
  const active =
    ready && identifier.test(style) && status.inventory.in_stock > 0;
  const shop: Shop = {
    theme,
    style,
    session: client.session,
    client: {
      compare: async ({ session_id, ...query }, _key, signal) => {
        setFeedback("");
        setError("");
        try {
          const preview = await client.send<Model["PreviewResult"]>(
            route + "/preview",
            "POST",
            { revision: status.revision, query },
            { signal },
          );
          if (signal.aborted) throw new DOMException("Прервано", "AbortError");
          available.current = preview.available;
          if (preview.verified) {
            await run(refresh);
          } else if (preview.result.status !== "need_input") {
            setError(
              "Нет подходящего доступного размера. Проверьте код карточки, мерки и остатки.",
            );
          }
          return preview.result;
        } catch (e) {
          if (!signal.aborted) setError(describe(e));
          throw e;
        }
      },
      available: async (sku) => available.current.includes(sku),
    },
    onSelectSku: (sku) =>
      setFeedback("Тестовый выбор · " + sku + ". Корзина не изменена."),
    onManual: () =>
      setFeedback("На витрине здесь будет переход к штатному выбору размера."),
    manualLabel: "Выбрать размер в магазине",
  };
  return (
    <section className="try-it" aria-label="Пример витрины">
      <div className="line">
        <h2>Предпросмотр</h2>
        <div className="devices">
          <button
            className="icon-btn"
            aria-label="Во всю ширину"
            aria-pressed={!phone}
            onClick={() => setPhone(false)}
          >
            <Monitor size={18} />
          </button>
          <button
            className="icon-btn"
            aria-label="На телефоне"
            aria-pressed={phone}
            onClick={() => setPhone(true)}
          >
            <Smartphone size={17} />
          </button>
        </div>
      </div>
      <div className="preview-field">
        <label>
          Код карточки
          <input
            value={style}
            onChange={(e) => setStyle(e.target.value.trim())}
            maxLength={80}
            spellCheck={false}
            placeholder="style_id из каталога"
          />
        </label>
        <div className="preview-state">
          {!ready ? (
            "Сохраните черновик, чтобы проверить подбор."
          ) : !status.inventory.in_stock ? (
            "Для проверки добавьте обмеры и ненулевые остатки."
          ) : !identifier.test(style) ? (
            "Укажите код из каталога. Допустимы латиница, цифры и символы . _ -"
          ) : status.verified && style === status.tested_style ? (
            <span className="positive">
              <CheckCircle2 size={16} />
              Проверено на сетке {status.catalog_version}
            </span>
          ) : (
            "Введите мерки в виджете. Это проверка без записи в аналитику."
          )}
        </div>
        <div className={"preview-shell" + (phone ? " phone" : "")}>
          <div ref={panel} inert={!active} className="preview-host" />
          {canvas &&
            createPortal(
              <Widget
                key={
                  style +
                  ":" +
                  status.revision +
                  ":" +
                  String(active) +
                  ":" +
                  theme.unit
                }
                shop={shop}
              />,
              canvas,
            )}
        </div>
        {error && <Alert>{error}</Alert>}
        {feedback && (
          <p className="msg good" role="status">
            {feedback}
          </p>
        )}
        {ready && status.verified && (
          <button className="btn primary" onClick={open}>
            К подключению <ArrowRight size={17} />
          </button>
        )}
      </div>
    </section>
  );
}

function previewLink(value: string | null | undefined) {
  if (!value) return null;
  try {
    return link(value);
  } catch {
    return null;
  }
}

export function Branding(props: Studio) {
  const { status, client, run, busy, pending } = props;
  const [theme, setTheme] = useState<Theme>(status.draft ?? initial);
  const [base, setBase] = useState(status.revision);
  const dirty = !equivalent(theme, status.draft ?? initial);
  const ready = !!status.draft && !dirty && status.revision === base;
  const imageField = useRef<HTMLInputElement>(null);
  const importField = useRef<HTMLInputElement>(null);
  useEffect(() => {
    pending(dirty);
    return () => pending(false);
  }, [dirty, pending]);
  const update = (changes: Partial<Theme>) =>
    setTheme((t) => ({ ...t, ...changes }));
  async function save(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    await run(async () => {
      const next = await client.send<Status>(route, "PUT", {
        revision: base,
        theme: checked(theme),
      });
      setTheme(next.draft!);
      setBase(next.revision);
    }, "Черновик сохранён. Проверьте его в окне предпросмотра.");
  }
  async function load(field: HTMLInputElement, kind: "image" | "file") {
    const f = field.files?.[0];
    field.value = "";
    if (!f) return;
    await run(async () => {
      if (kind === "image") update({ logo: await picture(f) });
      else {
        if (f.size > 150000)
          throw new InputError("Размер файла оформления превышает 150 КБ.");
        setTheme(restore(await f.text()));
      }
    });
  }
  const sample: Theme = {
    ...theme,
    name: theme.name.trim() || "Ваш магазин",
    headline: theme.headline.trim() || initial.headline,
    intro: theme.intro.trim() || initial.intro,
    button: theme.button.trim() || initial.button,
    accent: hex.test(theme.accent) ? theme.accent : initial.accent,
    support_url: previewLink(theme.support_url),
    privacy_url: previewLink(theme.privacy_url),
  };
  return (
    <>
      <div className="page-head">
        <div>
          <h1>Оформление</h1>
          <p>
            Настройте виджет под свой магазин. Покупатели увидят изменения после
            публикации.
          </p>
        </div>
        <div className="inline-tools">
          <input
            hidden
            ref={importField}
            type="file"
            accept=".json,application/json"
            aria-label="Файл оформления"
            onChange={(e) => void load(e.target, "file")}
          />
          <button
            className="btn quiet"
            disabled={busy}
            onClick={() => {
              if (
                !dirty ||
                window.confirm("Заменить изменения оформлением из файла?")
              )
                importField.current?.click();
            }}
          >
            <Upload size={16} />
            Загрузить
          </button>
          <button
            className="btn quiet"
            disabled={busy}
            onClick={() => void run(async () => exportTheme(theme))}
          >
            <Download size={16} />
            Скачать
          </button>
        </div>
      </div>
      <div className="designer">
        <form className="editor" onSubmit={save}>
          <fieldset className="panel stack" disabled={busy}>
            <div className="line">
              <h2>Стиль компании</h2>
              <span
                className={"pill " + (dirty ? "amber" : ready ? "green" : "")}
              >
                {dirty ? "Изменён" : ready ? "Сохранён" : "Черновик"}
              </span>
            </div>
            <label>
              Название магазина
              <input
                required
                value={theme.name}
                maxLength={64}
                placeholder="Как на вашей витрине"
                onChange={(e) => update({ name: e.target.value })}
              />
            </label>
            <div className="logo-box">
              <input
                ref={imageField}
                type="file"
                hidden
                accept="image/png,image/jpeg,image/webp"
                aria-label="Файл логотипа"
                onChange={(e) => void load(e.target, "image")}
              />
              <div className="inline-tools">
                <button
                  type="button"
                  className="btn quiet"
                  onClick={() => imageField.current?.click()}
                >
                  <ImagePlus size={17} />
                  {theme.logo ? "Заменить логотип" : "Добавить логотип"}
                </button>
                {theme.logo && (
                  <button
                    className="icon-btn"
                    type="button"
                    onClick={() => update({ logo: null })}
                    aria-label="Убрать логотип"
                  >
                    <Trash2 size={17} />
                  </button>
                )}
              </div>
              <small>
                {theme.logo
                  ? theme.logo.width + " × " + theme.logo.height + " пикселей"
                  : "PNG, JPEG или WebP до 2 МБ. Уменьшим до 256 × 96."}
              </small>
            </div>
            <div className="color-field">
              <label>
                Цвет кнопки
                <span className="palette-line">
                  <input
                    type="text"
                    value={theme.accent}
                    maxLength={7}
                    pattern="#[a-fA-F0-9]{6}"
                    required
                    spellCheck={false}
                    onChange={(e) => update({ accent: e.target.value })}
                  />
                </span>
              </label>
              <input
                type="color"
                aria-label="Выбрать цвет на палитре"
                value={sample.accent}
                onChange={(e) => update({ accent: e.target.value })}
              />
              <div className="paint">
                {palette.map((color, i) => (
                  <button
                    type="button"
                    key={color}
                    data-ink={i}
                    style={{ backgroundColor: color }}
                    aria-label={"Цвет " + color}
                    aria-pressed={
                      theme.accent.toLowerCase() === color.toLowerCase()
                    }
                    onClick={() => update({ accent: color })}
                  >
                    {theme.accent.toLowerCase() === color.toLowerCase() && (
                      <Check size={16} />
                    )}
                  </button>
                ))}
              </div>
            </div>
            <div className="form-grid">
              <label>
                <span>Скругление · {theme.rounded} px</span>
                <input
                  type="range"
                  min={0}
                  max={28}
                  step={1}
                  value={theme.rounded}
                  onChange={(e) => update({ rounded: Number(e.target.value) })}
                />
              </label>
              <label>
                Единицы по умолчанию
                <select
                  value={theme.unit}
                  onChange={(e) =>
                    update({ unit: e.target.value as Theme["unit"] })
                  }
                >
                  <option value="cm">Сантиметры</option>
                  <option value="in">Дюймы</option>
                </select>
              </label>
            </div>
          </fieldset>
          <fieldset className="panel stack" disabled={busy}>
            <h2>Текст виджета</h2>
            <label>
              Заголовок
              <input
                maxLength={64}
                value={theme.headline}
                required
                onChange={(e) => update({ headline: e.target.value })}
              />
            </label>
            <label>
              Пояснение
              <textarea
                rows={3}
                maxLength={200}
                required
                value={theme.intro}
                onChange={(e) =>
                  update({ intro: e.target.value.replace(/\s+/gu, " ") })
                }
              />
            </label>
            <label>
              Текст кнопки
              <input
                maxLength={40}
                required
                value={theme.button}
                onChange={(e) => update({ button: e.target.value })}
              />
            </label>
            <details>
              <summary>Ссылки магазина · необязательно</summary>
              <div className="stack">
                <p>
                  Пустые ссылки скрыты. Укажите страницы своей компании без
                  параметров запроса.
                </p>
                <label>
                  Поддержка
                  <input
                    type="url"
                    maxLength={400}
                    value={theme.support_url ?? ""}
                    placeholder="https://"
                    onChange={(e) =>
                      update({ support_url: e.target.value || null })
                    }
                  />
                </label>
                <label>
                  Обработка данных
                  <input
                    type="url"
                    maxLength={400}
                    value={theme.privacy_url ?? ""}
                    placeholder="https://"
                    onChange={(e) =>
                      update({ privacy_url: e.target.value || null })
                    }
                  />
                </label>
              </div>
            </details>
          </fieldset>
          <div className="save-strip">
            <button
              type="submit"
              className="btn primary"
              disabled={busy || ready}
            >
              <Save size={17} />
              Сохранить черновик
            </button>
            {dirty && (
              <button
                type="button"
                className="btn plain"
                disabled={busy}
                onClick={() => setTheme(status.draft ?? initial)}
              >
                Отменить
              </button>
            )}
          </div>
        </form>
        <Preview {...props} ready={ready} theme={sample} />
      </div>
    </>
  );
}

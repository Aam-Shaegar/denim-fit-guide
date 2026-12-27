import { useEffect, useRef, useState, type FormEvent } from "react";
import { createRoot } from "react-dom/client";
import {
  Ruler,
  ChevronDown,
  ChevronRight,
  ArrowLeft,
  Check,
  Bell,
  MoveHorizontal,
  MoveVertical,
  ArrowRight,
} from "lucide-react";
import type { Shop, Result, Pair, Query } from "./sdk.js";
import { BrandMark, themeStyle } from "./brand.js";
import css from "./widget.css";

const zones = ["waist", "inseam", "hip", "rise"] as const;
type Zone = (typeof zones)[number];
const captions = {
  waist: "Пояс",
  inseam: "Внутренний шов",
  hip: "Бёдра",
  rise: "Высота посадки",
};
const guide = {
  waist:
    "Застегните джинсы. Разложите их без натяжения. Измерьте верхний край пояса от края до края.",
  inseam:
    "Измерьте одну штанину по внутреннему шву от пересечения швов до нижнего края.",
  hip: "Отступите 20 см вниз от пояса. Измерьте ширину поперёк обеих штанин.",
  rise: "Измерьте спереди расстояние от пересечения швов до верхнего края пояса.",
};
const number = (n: number) =>
  n.toLocaleString("ru-RU", { maximumFractionDigits: 2 });
const delta = (n: number) => (n > 0 ? "+" + number(n) : number(n));
const parse = (s: string) => Number(s.trim().replace(",", "."));
const fresh = () => crypto.randomUUID();

function Guide({ zone, focus }: { zone: Zone; focus: (z: Zone) => void }) {
  const line =
    zone === "waist"
      ? "M28 11H83"
      : zone === "hip"
        ? "M22 39H89"
        : zone === "rise"
          ? "M55 14V60"
          : "M56 59L67 153";
  return (
    <section className="steps">
      <svg viewBox="0 0 110 166" aria-label={captions[zone]} role="img">
        <path
          d="M27 11Q55 16 84 11L90 45L96 154L65 156L55 60L45 156L14 154L21 43Z"
          fill="#d5e0f6"
          stroke="#435982"
          strokeWidth="2"
        />
        <path
          d="M26 20Q55 25 86 20M51 23V53Q63 52 63 23M45 22Q40 40 22 38M67 22Q70 39 88 38"
          stroke="#435982"
          fill="none"
        />
        <path d={line} stroke="#143de1" strokeWidth="5" strokeLinecap="round" />
      </svg>
      <div>
        <b>
          {zones.indexOf(zone) + 1} / {zones.length} · {captions[zone]}
        </b>
        <p>{guide[zone]}</p>
        <button
          type="button"
          className="text"
          onClick={() => focus(zones[(zones.indexOf(zone) + 1) % zones.length])}
        >
          Следующая мерка <ChevronRight size={16} />
        </button>
      </div>
    </section>
  );
}

function Summary({ item, inch }: { item: Pair; inch: boolean }) {
  const unit = inch ? " in" : " см";
  const convert = (n: number) => (inch ? n / 2.54 : n);
  const w = item.waist_delta_cm,
    l = item.inseam_delta_cm;
  return (
    <div className="diff">
      <span>
        <MoveHorizontal size={17} />
        {!w
          ? "Пояс совпадает"
          : "Пояс " +
            (w > 0 ? "шире" : "уже") +
            " на " +
            number(convert(Math.abs(w))) +
            unit}
      </span>
      <span>
        <MoveVertical size={17} />
        {l ? "Длина " + delta(convert(l)) + unit : "Длина совпадает"}
      </span>
      {item.hip_delta_cm != null && (
        <span>
          По бёдрам {delta(convert(item.hip_delta_cm))}
          {unit}
        </span>
      )}
      {item.rise_delta_cm != null && (
        <span>
          Посадка {delta(convert(item.rise_delta_cm))}
          {unit}
        </span>
      )}
    </div>
  );
}

export class SelectionError extends Error {}

export function Widget({ shop }: { shop: Shop }) {
  const [zone, setZone] = useState<Zone>("waist");
  const [showGuide, setShowGuide] = useState(false);
  const [inch, setInch] = useState(shop.theme?.unit === "in");
  const [values, setValues] = useState({
    waist: "",
    inseam: "",
    hip: "",
    rise: "",
  });
  const [stretch, setStretch] = useState("");
  const [invalid, setInvalid] = useState<Zone>();
  const fields = useRef<Partial<Record<Zone, HTMLInputElement>>>({});
  const [cut, setCut] =
    useState<NonNullable<Query["reference"]["cut"]>>("straight");
  const [preference, setPreference] = useState<Query["preference"]>("same");
  const [extra, setExtra] = useState(false);
  const [required, setRequired] = useState(false);
  const [result, setResult] = useState<Result>();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [selected, setSelected] = useState("");
  const [sold, setSold] = useState("");
  const [subscribed, setSubscribed] = useState(false);
  const [reference, setReference] = useState("");
  const request = useRef<AbortController | null>(null);
  const key = useRef(fresh());
  const partial = useRef(false);
  const heading = useRef<HTMLHeadingElement>(null);
  const factor = inch ? 2.54 : 1;
  const unit = inch ? "дюймы" : "см";
  useEffect(() => {
    function manual() {
      request.current?.abort();
      setSelected("");
      setBusy(false);
    }
    shop.manualSelection?.addEventListener("change", manual);
    return () => {
      request.current?.abort();
      shop.manualSelection?.removeEventListener("change", manual);
    };
  }, [shop.manualSelection]);
  function focus(z: Zone) {
    setZone(z);
    shop.onMeasure?.(z);
  }
  function edit() {
    request.current?.abort();
    key.current = fresh();
    setInvalid(undefined);
    setResult(undefined);
    setError("");
    setBusy(false);
    setSelected("");
    setSold("");
    setSubscribed(false);
  }
  function changeUnit(next: boolean) {
    if (inch === next) return;
    edit();
    const nextValues = { ...values };
    for (const z of zones)
      if (values[z] && Number.isFinite(parse(values[z])))
        nextValues[z] = number((parse(values[z]) * factor) / (next ? 2.54 : 1));
    setValues(nextValues);
    setInch(next);
  }
  function chooseReference(id: string) {
    edit();
    setReference(id);
    const item = shop.references?.find((x) => x.id === id);
    setRequired(false);
    if (!item) {
      setValues({ waist: "", inseam: "", hip: "", rise: "" });
      setStretch("");
      setCut("straight");
      return;
    }
    setValues({
      waist: number(item.waist / factor),
      inseam: number(item.inseam / factor),
      hip: item.hip ? number(item.hip / factor) : "",
      rise: item.rise ? number(item.rise / factor) : "",
    });
    setStretch(item.stretch == null ? "" : String(item.stretch));
    setCut(item.cut);
    setExtra(true);
  }
  async function calculate(skip = false) {
    const read = (z: Zone) => Math.round(parse(values[z]) * factor * 10) / 10;
    for (const z of zones) {
      if (z === "hip" && (!values.hip || skip)) continue;
      if (z === "rise" && !values.rise) continue;
      if (
        !/^\d{1,3}([.,]\d{1,2})?$/.test(values[z].trim()) ||
        read(z) <= 0 ||
        read(z) > 200
      ) {
        setError(
          captions[z] +
            ". Введите длину больше нуля и не более " +
            number(200 / factor) +
            " " +
            unit +
            ".",
        );
        setInvalid(z);
        if (z === "hip" || z === "rise") setExtra(true);
        requestAnimationFrame(() => fields.current[z]?.focus());
        focus(z);
        return;
      }
    }
    setError("");
    setBusy(true);
    request.current?.abort();
    const control = new AbortController();
    request.current = control;
    if (skip !== partial.current) {
      key.current = fresh();
      partial.current = skip;
    }
    try {
      const data = await shop.client.compare(
        {
          session_id: shop.session.session_id,
          style_id: shop.style,
          preference,
          allow_partial: skip,
          reference: {
            waist_flat_cm: read("waist"),
            inseam_cm: read("inseam"),
            cut,
            ...(values.rise ? { rise_cm: read("rise") } : {}),
            ...(stretch !== "" ? { stretch: Number(stretch) } : {}),
            ...(values.hip && !skip ? { hip_flat_cm: read("hip") } : {}),
          },
        },
        key.current,
        control.signal,
      );
      if (control.signal.aborted) return;
      if (data.status === "need_input") {
        setRequired(true);
        setExtra(true);
        focus("hip");
        setInvalid("hip");
        requestAnimationFrame(() => fields.current.hip?.focus());
        setError(
          "Уточните ширину по бёдрам или продолжите по имеющимся меркам.",
        );
        return;
      }
      setRequired(false);
      setInvalid(undefined);
      setResult(data);
      requestAnimationFrame(() => heading.current?.focus());
    } catch {
      if (!control.signal.aborted)
        setError(
          "Сравнение недоступно. Повторите запрос или выберите размер вручную.",
        );
    } finally {
      if (!control.signal.aborted) setBusy(false);
    }
  }
  async function pick(item: Pair, decision: string) {
    request.current?.abort();
    const control = new AbortController();
    request.current = control;
    setBusy(true);
    setError("");
    try {
      const ok = await shop.client.available(item.sku);
      if (control.signal.aborted) return;
      if (!ok) {
        setSold(item.sku);
        return;
      }
      shop.onSelectSku(item.sku, decision);
      setSelected(item.sku);
    } catch (issue) {
      if (!control.signal.aborted)
        setError(
          issue instanceof SelectionError
            ? "Выберите этот размер вручную в карточке товара."
            : "Не удалось проверить наличие. Ваш выбор сохранён.",
        );
    } finally {
      if (!control.signal.aborted) setBusy(false);
    }
  }
  async function subscribe() {
    request.current?.abort();
    const control = new AbortController();
    request.current = control;
    setBusy(true);
    setError("");
    try {
      if (!shop.onSubscribe) return;
      await shop.onSubscribe(sold);
      if (!control.signal.aborted) setSubscribed(true);
    } catch {
      if (!control.signal.aborted)
        setError("Подписка не сохранена. Повторите попытку.");
    } finally {
      if (!control.signal.aborted) setBusy(false);
    }
  }
  function submit(e: FormEvent) {
    e.preventDefault();
    void calculate();
  }
  function input(z: Zone) {
    return (
      <label className="field">
        {captions[z]}
        <span>
          <input
            ref={(el) => {
              if (el) fields.current[z] = el;
              else delete fields.current[z];
            }}
            aria-invalid={invalid === z}
            aria-describedby={invalid === z && error ? "fit-error" : undefined}
            aria-label={captions[z] + ", " + (inch ? "дюймы" : "сантиметры")}
            inputMode="decimal"
            maxLength={6}
            placeholder={
              inch
                ? {
                    waist: "15,35",
                    inseam: "31,89",
                    hip: "19,29",
                    rise: "10,63",
                  }[z]
                : { waist: "39", inseam: "81", hip: "49", rise: "27" }[z]
            }
            value={values[z]}
            onFocus={() => focus(z)}
            onChange={(e) => {
              edit();
              setReference("");
              setValues({ ...values, [z]: e.target.value });
            }}
          />
          <small>{inch ? "in" : "см"}</small>
        </span>
      </label>
    );
  }
  const tied = result?.reason === "within_tolerance";
  const first = result?.candidates[0];
  return (
    <section
      className={shop.theme ? "box branded" : "box"}
      aria-label="Подбор размера"
      style={themeStyle(shop.theme)}
    >
      {shop.theme && <BrandMark theme={shop.theme} />}
      {!result ? (
        <form onSubmit={submit}>
          <div className="head">
            <h2>
              <Ruler size={21} />
              {shop.theme?.headline ?? "Подобрать размер"}
            </h2>
            <div className="switch" aria-label="Единицы">
              {[false, true].map((n) => (
                <button
                  type="button"
                  key={String(n)}
                  aria-pressed={inch === n}
                  onClick={() => changeUnit(n)}
                >
                  {n ? "in" : "см"}
                </button>
              ))}
            </div>
          </div>
          <p className="intro">
            {shop.theme?.intro ?? "Сравните с джинсами, которые хорошо сидят."}
          </p>
          {!!shop.references?.length && (
            <label className="ref">
              Эталон
              <select
                aria-label="Эталон"
                value={reference}
                onChange={(e) => chooseReference(e.target.value)}
              >
                <option value="">Ввести мерки вручную</option>
                {shop.references.map((r) => (
                  <option key={r.id} value={r.id}>
                    {r.label}
                  </option>
                ))}
              </select>
            </label>
          )}
          <div className="fields">
            {input("waist")}
            {input("inseam")}
          </div>
          <div className="links">
            <button
              type="button"
              className="text"
              onClick={() => setShowGuide(!showGuide)}
              aria-expanded={showGuide}
            >
              Как измерить <ChevronDown size={16} />
            </button>
            <button
              type="button"
              className="text"
              aria-expanded={extra}
              onClick={() => setExtra(!extra)}
            >
              Крой и посадка <ChevronDown size={16} />
            </button>
          </div>
          {showGuide && <Guide zone={zone} focus={focus} />}
          {extra && (
            <div className="more">
              <label>
                Крой вашей пары
                <select
                  value={cut}
                  onChange={(e) => {
                    edit();
                    setRequired(false);
                    setReference("");
                    setCut(e.target.value as typeof cut);
                  }}
                >
                  <option value="straight">Прямой</option>
                  <option value="slim">Узкий</option>
                  <option value="wide">Широкий</option>
                  <option value="tapered">Зауженный</option>
                </select>
              </label>
              <label>
                Посадка
                <select
                  value={preference}
                  onChange={(e) => {
                    edit();
                    setPreference(e.target.value as typeof preference);
                  }}
                >
                  <option value="same">Сохранить</option>
                  <option value="looser">Свободнее</option>
                  <option value="closer">Плотнее</option>
                </select>
              </label>
              {input("hip")}
              {input("rise")}
              <label className="field">
                Растяжимость по паспорту ткани, если известна
                <span>
                  <input
                    aria-label="Растяжимость ткани, проценты"
                    type="number"
                    min="0"
                    max="100"
                    step="1"
                    value={stretch}
                    onChange={(e) => {
                      edit();
                      setReference("");
                      setStretch(e.target.value);
                    }}
                  />
                  <small>%</small>
                </span>
              </label>
            </div>
          )}
          <button type="submit" className="primary" disabled={busy}>
            {busy ? "Сравниваем…" : (shop.theme?.button ?? "Сравнить размеры")}{" "}
            <ArrowRight size={18} />
          </button>
          {required && (
            <button
              type="button"
              disabled={busy}
              className="text skip"
              onClick={() => calculate(true)}
            >
              Продолжить без бёдер
            </button>
          )}
        </form>
      ) : (
        <>
          <button className="text back" onClick={edit}>
            <ArrowLeft size={17} />
            Изменить мерки
          </button>
          <h2 tabIndex={-1} ref={heading}>
            {!first
              ? "Оставим выбор за вами"
              : tied
                ? "Оба размера близки"
                : (result.status === "recommend" ? "Рекомендуем " : "Ближе ") +
                  first.size}
          </h2>
          {first ? (
            <p>
              {tied ? "Разница в пределах погрешности. " : ""}Допуск пояса ±
              {number(first.tolerance_cm.waist / factor)} {inch ? "in" : "см"} ·{" "}
              {first.source}
            </p>
          ) : (
            <p>
              Проверенных данных для уверенного выбора недостаточно. Откройте
              сетку магазина.
            </p>
          )}
          {result.candidates.map((item) => (
            <div key={item.sku} className="pair">
              {shop.theme && <span className="variant-name">{item.size}</span>}
              <Summary item={item} inch={inch} />
              {sold === item.sku ? (
                <div className="wait" role="status">
                  {item.size} закончился. Ваш выбор не изменён.
                  {shop.onSubscribe && (
                    <button disabled={busy || subscribed} onClick={subscribe}>
                      <Bell size={16} />
                      {subscribed
                        ? "Подписка оформлена"
                        : "Сообщить о поступлении"}
                    </button>
                  )}
                </div>
              ) : (
                <button
                  className={first === item && !tied ? "primary" : "outline"}
                  disabled={busy}
                  onClick={() => pick(item, result.decision_id)}
                >
                  {selected === item.sku ? (
                    <>
                      <Check size={18} />
                      Выбран {item.size}
                    </>
                  ) : (
                    "Выбрать " + item.size
                  )}
                </button>
              )}
            </div>
          ))}
          {!!first && (
            <p className="details">
              {result.unknown.includes("hip_fit") ? "Бёдра не оценены. " : ""}
              {result.unknown.includes("rise_fit")
                ? "Высота посадки не оценена. "
                : ""}
              {stretch === "" || first.stretch == null
                ? "Растяжимость не оценена. "
                : first.stretch === Number(stretch)
                  ? "Растяжимость совпадает. "
                  : first.stretch > Number(stretch)
                    ? "Ткань тянется сильнее. "
                    : "Ткань тянется слабее. "}
              {result.method === "measurements" ? "Сравнение по меркам. " : ""}
              {!shop.theme && <>№ {result.decision_id}</>}
            </p>
          )}
          {shop.theme && first && result.decision_id !== "preview" && (
            <details className="ticket">
              <summary>Номер для поддержки</summary>
              <code>{result.decision_id}</code>
            </details>
          )}
        </>
      )}
      {error && (
        <p role="alert" id="fit-error">
          {error}
        </p>
      )}
      {(error || result) && (
        <button type="button" className="text manual" onClick={shop.onManual}>
          {shop.manualLabel ?? "К размерной сетке магазина"}{" "}
          <ChevronRight size={16} />
        </button>
      )}
      {(shop.theme?.support_url || shop.theme?.privacy_url) && (
        <footer>
          {shop.theme.support_url && (
            <a
              target="_blank"
              rel="noopener noreferrer"
              href={shop.theme.support_url}
            >
              Задать вопрос
            </a>
          )}
          {shop.theme.privacy_url && (
            <a
              target="_blank"
              rel="noopener noreferrer"
              href={shop.theme.privacy_url}
            >
              Обработка данных
            </a>
          )}
        </footer>
      )}
    </section>
  );
}

export function surface(target: HTMLElement) {
  const container = target.shadowRoot ?? target.attachShadow({ mode: "open" });
  const styles = new CSSStyleSheet();
  styles.replaceSync(css);
  container.adoptedStyleSheets = [styles];
  const main = document.createElement("div");
  container.replaceChildren(main);
  return main;
}

export function mount(target: HTMLElement, shop: Shop) {
  const root = createRoot(surface(target));
  root.render(<Widget shop={shop} />);
  return () => root.unmount();
}

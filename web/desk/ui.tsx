import { useEffect, useRef, useState, type ReactNode } from "react";
import { AlertCircle, Check, Copy, X } from "lucide-react";
import type { components } from "../api.js";
import { ApiError, type DenimClient } from "../sdk.js";

export type Model = components["schemas"];
export type Identity = Model["Identity"];
export type Staff = Identity["role"];
export type Status = Model["ShowcaseState"];
export type Task = (
  action: () => Promise<unknown>,
  message?: string,
) => Promise<boolean>;
export type Actions = { client: DenimClient; run: Task; busy: boolean };
export const roles: Record<Staff, string> = {
  admin: "Администратор",
  technologist: "Технолог",
  analyst: "Аналитик",
  manager: "Категорийный менеджер",
  support: "Поддержка",
};
export const when = (value: string) =>
  new Date(value).toLocaleString("ru-RU", {
    day: "numeric",
    month: "short",
    year: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });
export const amount = (value: number) => value.toLocaleString("ru-RU");

const reasons: Record<string, string> = {
  invitation:
    "Ссылка истекла или уже использована. Запросите новое приглашение у администратора.",
  credentials:
    "Проверьте логин, пароль и текущий код. После пяти попыток подождите пять минут.",
  staff: "Код уже использован. Дождитесь следующего кода в приложении.",
  password_length: "Нужен пароль от 12 знаков, который отличается от логина.",
  account_changed:
    "Сведения о сотруднике изменились. Обновите список и проверьте роль.",
  external_account:
    "Этот логин используется для серверного входа. Укажите другой.",
  revision:
    "Настройки уже изменились. Обновите страницу и проверьте актуальную версию.",
  self_change: "Для изменения ваших прав нужен другой администратор.",
  active_origin: "Сначала войдите через другой адрес.",
  office_domain: "Адрес кабинета нельзя отключить на этой странице.",
  role: "Ваша роль не позволяет выполнить эту операцию.",
  experiment: "Дождитесь завершения активного эксперимента.",
  file: "Нужен корректный CSV в UTF-8 или Windows-1251.",
  header: "Проверьте заголовок. Нужны от 2 до 80 разных непустых столбцов.",
  row_limit:
    "В файле больше 20 000 строк. Подготовьте полный снимок в пределах лимита.",
  columns: "Проверьте длину значений и количество столбцов.",
  empty: "В файле нет записей. Добавьте строки после заголовка.",
  mapping:
    "Проверьте соответствие столбцов. Не назначайте один столбец дважды.",
  normalized_size:
    "Объём преобразованных данных превышает 5 МБ. Сократите значения.",
  preview_changed:
    "Сетка или остатки изменились. Вернитесь к столбцам и повторите проверку.",
  import_running:
    "Выполняется другой импорт. Проверьте раздел «Версии и задания».",
  stock_changed:
    "Остатки уже изменились. Обновите данные и заново сверьте значения.",
  catalog_changed: "Активная сетка изменилась. Обновите данные перед повтором.",
  confirm_removal: "Подтвердите исключение отсутствующих SKU.",
  preview_required:
    "Проверьте сохранённое оформление на карточке с доступным размером.",
  disabled: "Для показа подтвердите включение подбора.",
  domain_required: "Добавьте адрес сайта магазина и проверьте адрес кабинета.",
  no_previous: "Пока нет предыдущего оформления.",
  unpublished: "Опубликуйте оформление или возобновите показ виджета.",
  grid: "Для этого кода нет доступных обмеров. Сверьте карточку с действующим каталогом.",
  office_busy: "Сейчас много входов. Повторите через несколько секунд.",
};

export function describe(error: unknown) {
  if (error instanceof ApiError) {
    if (reasons[error.code]) return reasons[error.code];
    if (error.status === 422)
      return "Проверьте заполнение полей и формат значений.";
    if (error.status === 409)
      return "Данные изменились. Обновите страницу и повторите действие.";
    if (error.status === 429)
      return "Лимит запросов исчерпан. Повторите через минуту.";
    if (error.status === 403 || error.status === 401)
      return "Доступ закрыт. Проверьте права или войдите заново.";
  }
  if (error instanceof InputError) return error.message;
  return "Сервис не ответил. Проверьте подключение и актуальное состояние перед повтором.";
}
export class InputError extends Error {}

export function Emblem() {
  return (
    <svg
      className="emblem"
      width="38"
      height="38"
      viewBox="0 0 40 40"
      fill="none"
      aria-hidden="true"
    >
      <rect x="1" y="1" width="38" height="38" rx="11" fill="currentColor" />
      <path
        d="M11 11h10c6 0 10 3 10 9s-4 9-10 9H11l4-13h6l-2.6 8H21c2.8 0 4.5-1.6 4.5-4s-1.7-4-4.5-4H9.5Z"
        fill="#fff"
      />
      <path
        d="m8 26 2.4-7"
        stroke="#fcc367"
        strokeWidth="2.4"
        strokeLinecap="round"
        strokeDasharray="1 4"
      />
    </svg>
  );
}

export function Wordmark() {
  return (
    <div className="wordmark">
      <Emblem />
      <span>
        Denim<span>Fit Guide</span>
      </span>
    </div>
  );
}

export function Dialog({
  title,
  children,
  dismiss,
  busy = false,
}: {
  title: string;
  children: ReactNode;
  dismiss: () => void;
  busy?: boolean;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const target = dialog.current!;
    target.showModal();
    return () => target.close();
  }, []);
  return (
    <dialog
      ref={dialog}
      className="modal"
      aria-labelledby="modal-label"
      onCancel={(e) => {
        e.preventDefault();
        if (!busy) dismiss();
      }}
    >
      <div className="line">
        <h2 id="modal-label">{title}</h2>
        <button
          className="icon-btn"
          onClick={dismiss}
          aria-label="Закрыть"
          disabled={busy}
        >
          <X size={20} />
        </button>
      </div>
      {children}
    </dialog>
  );
}

export function Alert({ children }: { children: ReactNode }) {
  return (
    <p className="msg bad" role="alert">
      <AlertCircle size={18} />
      {children}
    </p>
  );
}

export function CopyText({
  value,
  label = "Скопировать",
}: {
  value: string;
  label?: string;
}) {
  const [copied, setCopied] = useState(false);
  const [error, setError] = useState(false);
  useEffect(() => {
    setCopied(false);
    setError(false);
  }, [value]);
  async function copy() {
    try {
      await navigator.clipboard.writeText(value);
      setCopied(true);
      setError(false);
    } catch {
      setError(true);
    }
  }
  return (
    <>
      <button type="button" className="btn quiet" onClick={copy}>
        {copied ? <Check size={16} /> : <Copy size={16} />}{" "}
        {copied ? "Скопировано" : label}
      </button>
      {error && <span role="alert">Выделите текст и скопируйте вручную.</span>}
    </>
  );
}

export type Company = {
  status: Status;
  settings: Model["Settings"];
  accounts: Model["Accounts"];
  health?: Model["Health"];
};
export type Control = Actions &
  Company & {
    problem: string;
    identity: Identity;
    pending: (active: boolean) => void;
    refresh: () => Promise<void>;
  };

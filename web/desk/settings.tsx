import { useState, type FormEvent } from "react";
import {
  AtSign,
  Building2,
  CircleCheck,
  Globe2,
  KeyRound,
  Link2,
  MailPlus,
  Settings2,
  ShieldCheck,
  Trash2,
  UserRound,
  X,
} from "lucide-react";
import {
  Alert,
  CopyText,
  Dialog,
  InputError,
  roles,
  when,
  type Control,
  type Staff,
  type Model,
} from "./ui.js";

type Member = Model["Account"];
const stateNames: Record<Member["state"], string> = {
  active: "Активен",
  external: "Внешний вход",
  expired: "Срок истёк",
  invited: "Приглашён",
};
function RoleMenu({ role }: { role: Staff }) {
  return (
    <label>
      Роль
      <select name="role" defaultValue={role}>
        {(Object.keys(roles) as Staff[]).map((r) => (
          <option key={r} value={r}>
            {roles[r]}
          </option>
        ))}
      </select>
    </label>
  );
}
type Action =
  { mode: "change" | "revoke" | "reset"; member: Member } | { mode: "invite" };
const title = {
  invite: "Пригласить сотрудника",
  change: "Изменить роль",
  reset: "Заменить доступ",
  revoke: "Отозвать доступ",
};

export function Team({
  identity,
  client,
  accounts,
  run,
  busy,
  problem,
}: Control) {
  const [dialog, setDialog] = useState<Action>();
  const [link, setLink] = useState<Model["Invited"]>();
  const [opened, setOpened] = useState("");
  async function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    if (!dialog) return;
    const values = new FormData(e.currentTarget);
    const change = dialog;
    const owner =
      change.mode === "invite"
        ? String(values.get("owner")).trim()
        : change.member.owner_id;
    const role = String(values.get("role"));
    const success = await run(
      async () => {
        if (change.mode === "reset" || change.mode === "invite") {
          setLink(
            await client.send<Model["Invited"]>("/v1/admin/invites", "POST", {
              owner,
              role: change.mode === "reset" ? change.member.role : role,
              previous:
                change.mode === "reset" ? change.member.changed_at : null,
            }),
          );
        } else {
          await client.send("/v1/admin/staff", "PUT", {
            owner,
            role: change.mode === "revoke" ? null : role,
          });
        }
      },
      change.mode === "revoke"
        ? "Доступ отозван."
        : change.mode === "change"
          ? "Роль обновлена. Сеансы сотрудника завершены."
          : "Приглашение создано.",
    );
    if (success) setDialog(undefined);
  }
  function open(action: Action) {
    setOpened("");
    setDialog(action);
  }
  return (
    <>
      <div className="page-head">
        <div>
          <h1>Команда</h1>
          <p>Личный вход и права для каждого сотрудника.</p>
        </div>
        <button
          className="btn primary"
          onClick={() => open({ mode: "invite" })}
        >
          <MailPlus size={18} />
          Пригласить
        </button>
      </div>
      <section className="panel">
        <div className="line">
          <h2>Сотрудники · {accounts.members.length}</h2>
          <ShieldCheck size={21} />
        </div>
        <p className="muted">
          Приглашение действует сутки. Смена роли закроет все текущие сеансы
          сотрудника.
        </p>
        {!accounts.members.length && (
          <p className="empty">
            Список пуст. Пригласите первого администратора для входа с паролем и
            одноразовым кодом.
          </p>
        )}
        {accounts.members.map((member) => {
          const mine = member.owner_id === identity.owner;
          const show = opened === member.owner_id;
          return (
            <article className="member" key={member.owner_id}>
              <div className="member-row">
                <div className="person">
                  <span className="avatar">
                    {member.owner_id.slice(0, 2).toUpperCase()}
                  </span>
                  <div>
                    <b>
                      {member.owner_id}
                      {mine ? " · Вы" : ""}
                    </b>
                    <small>{roles[member.role]}</small>
                  </div>
                </div>
                <span
                  className={
                    "pill " + (member.state === "active" ? "green" : "")
                  }
                >
                  {stateNames[member.state]}
                </span>
                {!mine && (
                  <button
                    className="btn quiet"
                    aria-expanded={show}
                    onClick={() => setOpened(show ? "" : member.owner_id)}
                  >
                    <Settings2 size={16} /> Доступ
                  </button>
                )}
              </div>
              {show && (
                <div className="member-actions">
                  {member.expires_at && (
                    <p>Ссылка до {when(member.expires_at)}</p>
                  )}
                  {["active", "external"].includes(member.state) && (
                    <button
                      className="btn quiet"
                      onClick={() => open({ mode: "change", member })}
                    >
                      <UserRound size={16} />
                      Изменить роль
                    </button>
                  )}
                  {member.state !== "external" && (
                    <button
                      className="btn quiet"
                      onClick={() => open({ mode: "reset", member })}
                    >
                      <KeyRound size={16} />
                      Новая ссылка
                    </button>
                  )}
                  <button
                    className="btn danger"
                    onClick={() => open({ mode: "revoke", member })}
                  >
                    <Trash2 size={16} />
                    Отозвать
                  </button>
                </div>
              )}
            </article>
          );
        })}
      </section>
      <section className="panel">
        <h2>Полномочия</h2>
        <dl className="rights">
          {Object.entries({
            admin:
              "Настройка компании, оформление и публикация, доступы, каталог и эксперименты.",
            technologist:
              "Обмеры и загрузки, остатки, изоляция партий и контроль исправлений.",
            manager: "Статистика возвратов и задания на проверку партии.",
            analyst: "Результаты эксперимента, затраты и выгрузка отчёта.",
            support:
              "Диагностика конкретного подбора по номеру без доступа к меркам покупателя.",
          }).map(([role, info]) => (
            <div key={role}>
              <dt>{roles[role as Staff]}</dt>
              <dd>{info}</dd>
            </div>
          ))}
        </dl>
      </section>
      {dialog && !link && (
        <Dialog
          title={title[dialog.mode]}
          busy={busy}
          dismiss={() => setDialog(undefined)}
        >
          <form className="stack" onSubmit={submit}>
            {dialog.mode === "invite" ? (
              <>
                <label>
                  Логин сотрудника
                  <input
                    name="owner"
                    required
                    pattern="[a-zA-Z0-9._\-]{1,80}"
                    maxLength={80}
                    placeholder="worker_01"
                    autoComplete="off"
                  />
                </label>
                <p>
                  Используйте латинские буквы, цифры, дефис, точку или
                  подчёркивание. Персональные сведения не нужны.
                </p>
                <RoleMenu role="support" />
              </>
            ) : (
              <>
                <strong className="person">
                  <AtSign size={17} />
                  {dialog.member.owner_id}
                </strong>
                {dialog.mode === "change" ? (
                  <>
                    <RoleMenu role={dialog.member.role} />
                    <p>Потребуется войти заново.</p>
                  </>
                ) : dialog.mode === "reset" ? (
                  <p>
                    Старое приглашение, пароль и коды утратят силу. Передайте
                    новую ссылку только после проверки личности сотрудника.
                  </p>
                ) : (
                  <p>
                    Участник потеряет доступ к кабинету. Для повторного входа
                    потребуется снова предоставить доступ.
                  </p>
                )}
              </>
            )}
            {problem && <Alert>{problem}</Alert>}
            <button
              className={
                "btn " + (dialog.mode === "revoke" ? "danger" : "primary")
              }
              disabled={busy}
            >
              {dialog.mode === "invite" ? "Создать ссылку" : title[dialog.mode]}
            </button>
          </form>
        </Dialog>
      )}
      {link && (
        <Dialog
          title="Приглашение готово"
          dismiss={() => {
            setLink(undefined);
            setDialog(undefined);
          }}
        >
          <div className="stack">
            <p>
              Передайте ссылку лично через защищённый канал. Мы не отправляем её
              автоматически. Скопируйте сейчас, после закрытия она недоступна.
            </p>
            <label>
              Одноразовая ссылка
              <textarea
                readOnly
                rows={3}
                value={link.link}
                onFocus={(e) => e.currentTarget.select()}
              />
            </label>
            <p className="muted">Действует до {when(link.expires_at)}.</p>
            <div className="line">
              <CopyText value={link.link} />
              <button
                className="btn primary"
                onClick={() => {
                  setLink(undefined);
                  setDialog(undefined);
                }}
              >
                Готово
              </button>
            </div>
          </div>
        </Dialog>
      )}
    </>
  );
}

export function Domains({ status, run, client, busy, problem }: Control) {
  const [remove, setRemove] = useState("");
  async function add(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const form = e.currentTarget;
    const site = String(new FormData(form).get("origin") ?? "").trim();
    const success = await run(async () => {
      let url: URL;
      try {
        url = new URL(site);
      } catch {
        throw new InputError("Введите адрес целиком вместе с https://.");
      }
      if (
        url.protocol !== "https:" ||
        url.username ||
        url.password ||
        url.search ||
        url.hash ||
        url.pathname !== "/"
      )
        throw new InputError(
          "Укажите только HTTPS-адрес витрины без пути и параметров.",
        );
      if (status.domains.includes(url.origin) || url.origin === status.origin)
        throw new InputError("Адрес уже подключён к компании.");
      await client.send("/v1/admin/domains", "PUT", {
        origin: url.origin,
        active: true,
      });
    }, "Витрина подключена.");
    if (success) form.reset();
  }
  async function disable() {
    if (
      await run(
        () =>
          client.send("/v1/admin/domains", "PUT", {
            origin: remove,
            active: false,
          }),
        "Доступ сайта закрыт.",
      )
    )
      setRemove("");
  }
  return (
    <section className="panel" id="domains">
      <div className="line">
        <h2>Сайты магазина</h2>
        <Globe2 size={21} />
      </div>
      <p>
        Разрешите показ только на сайтах своей компании. Адреса с www и без него
        добавляются отдельно.
      </p>
      {status.domains.map((domain) => (
        <div className="site" key={domain}>
          <span className="person">
            <CircleCheck size={17} />
            {domain}
          </span>
          {domain.startsWith("https://") && (
            <button
              className="icon-btn"
              type="button"
              aria-label={"Отключить " + domain}
              onClick={() => setRemove(domain)}
            >
              <X size={17} />
            </button>
          )}
        </div>
      ))}
      <form className="row-form" onSubmit={add}>
        <label>
          Адрес сайта
          <input
            type="url"
            required
            name="origin"
            placeholder="https://shop.example"
            maxLength={250}
            autoComplete="url"
            readOnly={busy}
          />
        </label>
        <button className="btn quiet" disabled={busy}>
          <Link2 size={16} />
          Добавить сайт
        </button>
      </form>
      {remove && (
        <Dialog
          title="Отключить сайт?"
          busy={busy}
          dismiss={() => setRemove("")}
        >
          <p>
            Все сеансы на {remove} будут завершены. Покупатели смогут
            пользоваться штатным выбором магазина.
          </p>
          {problem && <Alert>{problem}</Alert>}
          <button className="btn danger" onClick={disable} disabled={busy}>
            Отключить сайт
          </button>
        </Dialog>
      )}
    </section>
  );
}

export function Preferences(props: Control) {
  const { client, run, settings, busy, status, identity } = props;
  async function save(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const data = new FormData(e.currentTarget);
    await run(
      () =>
        client.send("/v1/admin/settings", "PUT", {
          revision: settings.revision,
          enabled: data.has("enabled"),
          integration_enabled: data.has("integration"),
          retention_days: Number(data.get("days")),
        }),
      "Настройки компании сохранены.",
    );
  }
  return (
    <>
      <div className="page-head">
        <div>
          <h1>Настройки компании</h1>
          <p>Доступ к витринам, приём данных и срок хранения диагностики.</p>
        </div>
      </div>
      <div className="two-col">
        <div>
          <section className="panel">
            <div className="line">
              <h2>Организация</h2>
              <Building2 size={21} />
            </div>
            <dl className="rights compact">
              <div>
                <dt>Код</dt>
                <dd>{identity.shop}</dd>
              </div>
              <div>
                <dt>Вход</dt>
                <dd>{status.origin}/office/</dd>
              </div>
              <div>
                <dt>Название</dt>
                <dd>{status.draft?.name ?? "Укажите в оформлении"}</dd>
              </div>
            </dl>
            {status.origin && (
              <CopyText
                label="Скопировать адрес входа"
                value={status.origin + "/office/"}
              />
            )}
          </section>
          <Domains {...props} />
        </div>
        <section className="panel">
          <h2>Работа сервиса</h2>
          <form className="stack" key={settings.revision} onSubmit={save}>
            <label className="switch-row">
              <span>
                Включить подбор размеров
                <small>
                  Общий переключатель для виджета и клиентской библиотеки.
                  Ручной выбор остаётся доступен.
                </small>
              </span>
              <input
                type="checkbox"
                name="enabled"
                defaultChecked={settings.enabled}
              />
            </label>
            <label className="switch-row">
              <span>
                Принимать данные от магазина
                <small>
                  Серверные события заказов, интеграция с учётной системой и
                  остатки. Для гостевого виджета не требуется.
                </small>
              </span>
              <input
                type="checkbox"
                name="integration"
                defaultChecked={settings.integration_enabled}
              />
            </label>
            <label>
              Хранение диагностики, дней
              <input
                type="number"
                name="days"
                required
                min={1}
                max={365}
                defaultValue={settings.retention_days}
              />
            </label>
            <p>
              От 1 до 365 дней. Уменьшение срока ограничит поиск старых решений.
              Фоновая очистка выполняется отдельно.
            </p>
            <button className="btn primary" disabled={busy}>
              Сохранить настройки
            </button>
          </form>
        </section>
      </div>
    </>
  );
}

const auditNames: Record<string, string> = {
  settings: "Настройки магазина",
  role: "Изменение прав",
  domain: "Витрина",
  office_invite: "Выдано приглашение",
  office_reset: "Новый доступ",
  office_activated: "Активирован вход",
  office_login: "Вход в кабинет",
  showcase_draft: "Сохранено оформление",
  showcase_check: "Проверка виджета",
  showcase_publish: "Оформление опубликовано",
  showcase_enable: "Подбор включён",
  showcase_pause: "Показ приостановлен",
  showcase_resume: "Показ возобновлён",
  showcase_rollback: "Возврат оформления",
  catalog_submit: "Передан каталог",
  catalog_restore: "Возврат версии каталога",
  catalog_reuse: "Использована готовая сетка",
  catalog_stock: "Обновлены остатки",
  diagnostic: "Поиск решения",
  onboard: "Создана организация",
  suspend: "Организация приостановлена",
  export: "Выгрузка данных",
};

export function Journal({ settings }: Control) {
  const [query, setQuery] = useState("");
  const rows = settings.audit.filter((item) =>
    [item.action, auditNames[item.action], item.operator, item.target]
      .join(" ")
      .toLowerCase()
      .includes(query.trim().toLowerCase()),
  );
  return (
    <>
      <div className="page-head">
        <div>
          <h1>Журнал действий</h1>
          <p>
            Последние 50 событий компании. Время указано для вашего часового
            пояса.
          </p>
        </div>
      </div>
      <section className="panel">
        <label>
          Поиск по событиям
          <input
            type="search"
            value={query}
            placeholder="Сотрудник, действие или объект"
            onChange={(e) => setQuery(e.target.value)}
          />
        </label>
        {rows.map((entry, i) => (
          <div className="journal-row" key={i}>
            <div>
              <b>{auditNames[entry.action] ?? entry.action}</b>
              <small>{entry.target}</small>
            </div>
            <span>{entry.operator}</span>
            <time dateTime={entry.occurred_at}>{when(entry.occurred_at)}</time>
          </div>
        ))}
        {!rows.length && <p className="empty">Событий по этому запросу нет.</p>}
      </section>
    </>
  );
}

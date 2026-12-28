import assert from "node:assert/strict";
import { randomBytes, randomUUID } from "node:crypto";
import { spawnSync } from "node:child_process";
import { administrator } from "./embed.mjs";

export function currentCode(secret) {
  const res = spawnSync(
    ".venv/bin/python",
    ["-c", "import pyotp, sys; print(pyotp.TOTP(sys.stdin.read()).now())"],
    { input: secret, encoding: "utf8" },
  );
  if (res.status !== 0) throw new Error("Cannot verify test factor");
  return res.stdout.trim();
}

export async function activate(page, link, password) {
  const where = new URL(link);
  assert.match(where.origin, /^https?:\/\/127\.0\.0\.1:\d+$/);
  try {
    await page.goto(link);
  } catch {
    throw new Error("Enrollment page could not load");
  }
  await page.getByText("Ввести ключ вручную").click();
  assert.ok(page.url() === where.origin + "/office/");
  const factor = await page.locator(".factor-key").textContent();
  if (!/^[A-Z2-7]{32}$/.test(factor)) throw new Error("Factor format");
  const matrix = page.getByRole("img", { name: "QR-код для настройки входа" });
  assert.ok(await matrix.evaluate((n) => n.width > 0 && n.width === n.height));
  await page.locator('[name="password"]').fill(password);
  await page.locator('[name="repeat"]').fill(password);
  const remaining = 30000 - (Date.now() % 30000);
  if (remaining < 1600) await page.waitForTimeout(remaining + 40);
  await page.locator('[name="code"]').fill(currentCode(factor));
  const activation = page.waitForResponse(
    (r) => r.url() === where.origin + "/office/activate",
  );
  await page.getByRole("button", { name: "Активировать доступ" }).click();
  assert.equal((await activation).status(), 204);
  await page.locator(".account").waitFor();
  assert.ok(
    !(await page.evaluate(() =>
      /(?:denim-local|__Host-denim)=/.test(document.cookie),
    )),
  );
  assert.ok(
    await page.evaluate(
      () => !Object.keys(localStorage).some((k) => k.includes("access")),
    ),
  );
  return factor;
}

export async function checkOffice({
  page,
  context,
  origin,
  shot,
  accessibility,
}) {
  await page.setViewportSize({ width: 1366, height: 930 });
  const api = await administrator(context, origin);
  const owner = "owner_" + randomUUID().slice(0, 8);
  const extra = "user_" + randomUUID().slice(0, 8);
  const button = (name) => page.getByRole("button", { name, exact: true });
  async function visit(name) {
    if (page.viewportSize().width <= 960) await button("Открыть меню").click();
    await page
      .getByRole("navigation")
      .getByRole("button", { name, exact: true })
      .click();
  }
  async function invite(login, role) {
    await button("Пригласить").click();
    const modal = page.getByRole("dialog");
    await modal.getByLabel("Логин сотрудника").fill(login);
    await modal.getByLabel("Роль").selectOption(role);
    await button("Создать ссылку").click();
    const invite = await modal.getByLabel("Одноразовая ссылка").inputValue();
    await button("Готово").click();
    return invite;
  }
  try {
    await page.goto(origin + "/studio.html");
    await page.locator(".hero").waitFor();
    await visit("Команда");
    const link = await invite(owner, "admin");
    const office = new URL(link).origin;
    const pageResponse = await page.goto(office + "/office/");
    assert.equal(pageResponse.status(), 200);
    assert.match(
      pageResponse.headers()["content-security-policy"],
      /frame-ancestors 'none'/,
    );
    assert.equal(pageResponse.headers()["cache-control"], "no-store");

    await page.getByRole("heading", { name: "Вход в кабинет" }).waitFor();
    await accessibility();
    await shot("office-login");
    await activate(page, link, randomBytes(26).toString("base64url"));
    await page.locator(".hero").waitFor();
    await page.reload();
    await page.locator(".hero").waitFor();
    await accessibility();
    await shot("office-overview");
    await visit("Команда");
    await invite(extra, "support");
    const member = page.locator(".member").filter({ hasText: extra });
    await member.getByRole("button", { name: "Доступ" }).click();
    await member.getByRole("button", { name: "Отозвать" }).click();
    await page
      .getByRole("dialog")
      .getByRole("button", { name: "Отозвать доступ" })
      .click();
    await member.waitFor({ state: "detached" });
    await page.setViewportSize({ width: 390, height: 844 });
    await button("Открыть меню").click();
    assert.ok(
      await button("Закрыть меню").evaluate(
        (n) => n === document.activeElement,
      ),
    );
    await page.keyboard.press("Escape");
    await button("Открыть меню").waitFor();
    assert.ok(
      await button("Открыть меню").evaluate(
        (n) => n === document.activeElement,
      ),
    );
    await visit("Настройки");
    const address = page.getByLabel("Адрес сайта", { exact: true });
    const domain = "https://control-" + owner.slice(6) + ".example";
    const site = page.getByText(domain, { exact: true });
    const add = button("Добавить сайт");
    const request = () =>
      page.waitForResponse(
        (response) =>
          response.url() === office + "/v1/admin/domains" &&
          response.request().method() === "PUT",
      );
    await address.fill(domain + "/private");
    await add.click();
    await page.getByText(/Укажите только HTTPS-адрес витрины/).waitFor();
    assert.equal(await address.inputValue(), domain + "/private");
    assert.equal(await site.count(), 0);
    await address.fill(domain + "/");
    await address.blur();
    assert.equal(await address.inputValue(), domain + "/");
    const [connected] = await Promise.all([request(), add.click()]);
    assert.equal(connected.status(), 200);
    assert.deepEqual(connected.request().postDataJSON(), {
      origin: domain,
      active: true,
    });
    await site.waitFor();
    await page.locator("#domains input:read-write").waitFor();
    assert.equal(await address.inputValue(), "");
    await button("Отключить " + domain).click();
    const [removed] = await Promise.all([
      request(),
      button("Отключить сайт").click(),
    ]);
    assert.equal(removed.status(), 200);
    await site.waitFor({ state: "detached" });
    await accessibility();
    assert.ok(
      await page.evaluate(() => document.documentElement.scrollWidth <= 390),
    );
    await visit("Журнал действий");
    await page.getByText("Активирован вход", { exact: true }).first().waitFor();
    await button("Открыть меню").click();
    await button("Выйти из кабинета").click();
    await page.getByRole("heading", { name: "Вход в кабинет" }).waitFor();
    await page.reload();
    await page.getByRole("heading", { name: "Вход в кабинет" }).waitFor();
    console.log(
      "Company desk, invitation, actual TOTP enrollment, session reload, access revocation, domain, audit, logout and axe",
    );
  } finally {
    for (const user of [owner, extra])
      await api("/v1/admin/staff", "PUT", { owner: user, role: null });
    await api("/v1/session", "DELETE");
  }
}

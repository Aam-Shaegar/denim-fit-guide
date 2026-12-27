import { chromium } from "playwright";
import { createServer } from "node:https";
import assert from "node:assert/strict";
import { createHash, X509Certificate, randomBytes } from "node:crypto";
import { readFile, readdir, writeFile } from "node:fs/promises";
import { join } from "node:path";
import { activate, currentCode } from "./office.mjs";

const [root, stage] = process.argv.slice(2);
assert.ok(["initial", "restored", "reset"].includes(stage));
const home = join(root, stage === "initial" ? "original" : "restored");
const info = JSON.parse(await readFile(join(home, "instance.json"), "utf8"));
assert.match(info.shop, /^trial[a-f0-9]{10}$/);
assert.equal(info.admin, "director");
assert.equal(info.office, "https://127.0.0.1:" + info.port);
const origin = info.office;
const path = join(root, "trial-access");
const cert = await readFile(join(home, "secrets/edge-cert"));
const key = await readFile(join(home, "secrets/edge-key"));
const spki = createHash("sha256")
  .update(
    new X509Certificate(cert).publicKey.export({ type: "spki", format: "der" }),
  )
  .digest("base64");
let snippet = "";
const site = createServer({ cert, key }, (req, res) => {
  res.setHeader("Content-Type", "text/html; charset=utf-8");
  res.end(`<!doctype html><html lang="ru"><title>Контрольная витрина</title><body><main>
    <h1>Прямой крой</h1>
    <label>Размер<select id="size"><option value="DEMO-29">W29/L32</option><option value="DEMO-30">W30/L32</option></select></label>
    ${snippet}</main></body></html>`);
});
const saved =
  stage === "initial" ? null : JSON.parse(await readFile(path, "utf8"));
await new Promise((resolve, reject) =>
  site.once("error", reject).listen(saved?.port ?? 0, "127.0.0.1", resolve),
);
const port = site.address().port;
const domain = "https://127.0.0.1:" + port;
const browser = await chromium.launch({
  args: ["--ignore-certificate-errors-spki-list=" + spki],
});
let step = "start";
try {
  const actor = await browser.newContext({
    locale: "ru-RU",
    viewport: { width: 1366, height: 940 },
  });
  const page = await actor.newPage();
  const problems = [];
  page.on("pageerror", () => problems.push("uncaught"));
  page.on("console", (m) => {
    if (/Content Security Policy/i.test(m.text())) problems.push("csp");
  });
  page.setDefaultTimeout(11000);
  const exact = (name) => page.getByRole("button", { name, exact: true });
  const go = (name) =>
    page
      .getByRole("navigation")
      .getByRole("button", { name, exact: true })
      .click();
  const input = (name) => page.getByLabel(name, { exact: true });
  const click = (name) => exact(name).click();
  const capture = async (name) => {
    if (!process.env.TF_TRIAL_IMAGES) return;
    await page.evaluate(() => document.fonts.ready);
    await page.screenshot({
      path: join(process.env.TF_TRIAL_IMAGES, name + ".png"),
      fullPage: true,
    });
  };
  const enrollment = async () => {
    const result = join(home, "result");
    const links = (await readdir(result)).filter((name) =>
      /^invite-[0-9a-f]{12}\.txt$/.test(name),
    );
    assert.equal(links.length, 1);
    const link = (await readFile(join(result, links[0]), "utf8")).trim();
    assert.ok(link.startsWith(origin + "/office/#activate="));
    const password = randomBytes(26).toString("base64url");
    const factor = await activate(page, link, password);
    const sessions = await actor.cookies(origin);
    assert.ok(
      sessions.length === 1 &&
        sessions[0].name === "__Host-denim" &&
        sessions[0].secure &&
        sessions[0].httpOnly &&
        sessions[0].sameSite === "Strict",
    );
    return { password, factor, sessions, port, issued: Date.now() };
  };
  const checkSession = async () => {
    await actor.addCookies(saved.sessions);
    const response = await page.goto(origin + "/office/");
    assert.equal(response.status(), 200);
    await page.getByRole("heading", { name: "Вход в кабинет" }).waitFor();
    const revoked = await page.evaluate(
      async () =>
        (await fetch("/office/me", { headers: { "X-Fit-Office": "1" } }))
          .status,
    );
    assert.equal(revoked, 403);
    await actor.clearCookies();
  };
  if (stage === "initial") {
    step = "enrollment";
    const access = await enrollment();
    await writeFile(path, JSON.stringify(access), { flag: "wx", mode: 0o600 });
    await page.locator(".hero").waitFor();
    await capture("company-new");
    step = "domain";
    await go("Настройки");
    await input("Адрес сайта").fill(domain);
    await click("Добавить сайт");
    await page.getByText(domain, { exact: true }).waitFor();
    step = "import";
    await go("Каталог");
    await click("Загрузить CSV");
    const download = page.waitForEvent("download");
    await click("Учебный пример");
    const file = await (await download).path();
    await input("Файл каталога").setInputFiles({
      name: "trial.csv",
      mimeType: "text/csv",
      buffer: await readFile(file),
    });
    await click("Проверить файл");
    await page.getByText("Ошибок нет", { exact: true }).waitFor();
    await click("Применить каталог");
    await input("Остаток DEMO-30").waitFor({ timeout: 24000 });
    assert.equal(await input("Остаток DEMO-30").inputValue(), "3");
    await capture("company-items");
    step = "preview";
    await go("Оформление");
    await input("Название магазина").fill("Прямая линия");
    await click("Сохранить черновик");
    await page.getByText("Сохранён", { exact: true }).waitFor();
    await input("Код карточки").fill("DEMO-blue");
    await page.getByLabel("Пояс, сантиметры").fill("39");
    await page.getByLabel("Внутренний шов, сантиметры").fill("81");
    await click("Сравнить размеры");
    await page.getByText(/Проверено на сетке/).waitFor();
    await capture("company-preview");
    step = "publish";
    await click("К подключению");
    await click("Опубликовать");
    const modal = page.getByRole("dialog");
    await modal.getByRole("checkbox").check();
    await modal
      .getByRole("button", { name: "Опубликовать", exact: true })
      .click();
    await modal.waitFor({ state: "detached" });
    await exact("Приостановить").waitFor();
    await capture("company-live");
  } else {
    step = "revoke";
    await checkSession();
    if (stage === "restored") {
      step = "login";
      const wait = Math.max(saved.issued + 30100 - Date.now(), 0);
      if (wait) await page.waitForTimeout(wait);
      await page.locator('[name="username"]').fill(info.admin);
      await page.locator('[name="password"]').fill(saved.password);
      const left = 30000 - (Date.now() % 30000);
      if (left < 1600) await page.waitForTimeout(left + 80);
      await page.locator('[name="code"]').fill(currentCode(saved.factor));
      await click("Войти");
      await page.locator(".hero").waitFor();
      await capture("company-restored");
      await writeFile(
        path,
        JSON.stringify({ ...saved, sessions: await actor.cookies(origin) }),
        { mode: 0o600 },
      );
    } else {
      step = "renewed invitation";
      await enrollment();
      await page.locator(".hero").waitFor();
    }
    await go("Каталог");
    await input("Остаток DEMO-30").waitFor();
    assert.equal(await input("Остаток DEMO-30").inputValue(), "3");
    await go("Подключение");
    await exact("Приостановить").waitFor();
  }
  step = "storefront";
  snippet = await page.getByLabel("Готовый код").inputValue();
  assert.ok(snippet.includes('data-style="DEMO-blue"'));
  const visitor = await browser.newContext({
    locale: "ru-RU",
    viewport: { width: 390, height: 844 },
  });
  const product = await visitor.newPage();
  product.setDefaultTimeout(12000);
  const loaded = product.waitForResponse(
    (r) =>
      r.url() === origin + "/embed/start" && r.request().method() === "POST",
  );
  await product.goto(domain);
  const response = await loaded;
  assert.equal(response.status(), 200);
  assert.equal(response.headers()["access-control-allow-origin"], domain);
  await product.getByText("Прямая линия", { exact: true }).waitFor();
  await product.getByLabel("Пояс, сантиметры").fill("39");
  await product.getByLabel("Внутренний шов, сантиметры").fill("81");
  await product.getByRole("button", { name: "Сравнить размеры" }).click();
  await product.getByRole("button", { name: "Выбрать W30/L32" }).click();
  await product.getByRole("button", { name: "Выбран W30/L32" }).waitFor();
  assert.equal(await product.locator("#size").inputValue(), "DEMO-30");
  step = "connection";
  await click("Проверить подключение");
  await page.getByText("Сравнение выполнено", { exact: true }).waitFor();
  if (stage === "initial") await capture("company-check");
  if (stage === "initial") {
    step = "visibility";
    for (const label of ["Приостановить", "Возобновить"]) {
      await click(label);
      const dialog = page.getByRole("dialog");
      await dialog.getByRole("button", { name: label, exact: true }).click();
      await dialog.waitFor({ state: "detached" });
    }
    await exact("Приостановить").waitFor();
    await click("Проверить подключение");
    await page.getByText("Нет сеанса", { exact: true }).waitFor();
    await product.getByRole("button", { name: "Изменить мерки" }).click();
    await product.getByLabel("Пояс, сантиметры").fill("38.9");
    const denied = product.waitForResponse(
      (r) =>
        r.url() === origin + "/embed/compare" &&
        r.request().method() === "POST",
    );
    await product.getByRole("button", { name: "Сравнить размеры" }).click();
    assert.equal((await denied).status(), 403);
    assert.equal(await product.locator("#size").inputValue(), "DEMO-30");
    await product.reload();
    await product.getByText("Прямая линия", { exact: true }).waitFor();
    console.log(
      "Paused guest stays revoked and the native selection survives.",
    );
  }
  assert.deepEqual(problems, []);
  console.log(
    stage,
    "OK · HTTPS, office, catalog, published theme, cross-origin W30/L32",
  );
} catch (error) {
  const at = String(error.stack).match(/tools[/]([a-z]+\.mjs):(\d+):/);
  console.error(stage, step, at?.[0], error.name, error.code ?? "");
  process.exitCode = 1;
} finally {
  await browser.close();
  site.close();
}

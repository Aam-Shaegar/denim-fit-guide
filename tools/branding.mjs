import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import { administrator } from "./embed.mjs";

export async function checkBranding({
  page,
  context,
  origin,
  shot,
  accessibility,
}) {
  await page.setViewportSize({ width: 1366, height: 940 });
  const api = await administrator(context, origin);
  const route = "/v1/admin/showcase";
  const before = await api(route);
  const button = (name) => page.getByRole("button", { name, exact: true });
  const visit = async (name) => {
    if (page.viewportSize().width <= 960) await button("Открыть меню").click();
    await page
      .getByRole("navigation")
      .getByRole("button", { name, exact: true })
      .click();
  };
  const publish = async (name) => {
    await button(name).click();
    const modal = page.getByRole("dialog");
    await modal.waitFor();
    const enable = modal.getByRole("checkbox");
    if (await enable.count()) await enable.check();
    await modal.getByRole("button", { name, exact: true }).click();
    await modal.waitFor({ state: "detached" });
    return api(route);
  };
  try {
    await page.goto(origin + "/studio.html");
    await page.locator(".hero").waitFor();
    await visit("Оформление");
    const logo = page.getByLabel("Файл логотипа");
    await logo.setInputFiles({
      name: "mark.svg",
      mimeType: "image/svg+xml",
      buffer: Buffer.from("<svg/>"),
    });
    await page.getByText(/Выберите PNG/).waitFor();
    const png = await page.evaluate(() => {
      const image = document.createElement("canvas");
      image.width = 400;
      image.height = 400;
      const ctx = image.getContext("2d");
      ctx.fillStyle = "#204637";
      ctx.fillRect(0, 0, 400, 400);
      ctx.strokeStyle = "#ffffff";
      ctx.lineWidth = 28;
      ctx.beginPath();
      ctx.moveTo(98, 266);
      ctx.lineTo(200, 114);
      ctx.lineTo(302, 266);
      ctx.stroke();
      return image.toDataURL("image/png").split(",")[1];
    });
    await logo.setInputFiles({
      name: "mark.png",
      mimeType: "image/png",
      buffer: Buffer.from(png, "base64"),
    });
    await page.getByText("96 × 96 пикселей").waitFor();
    const shop = page.getByLabel("Название магазина");
    const name = ["Линия", "Форма", "Ткань"].find(
      (value) => value !== before.live?.name && value !== before.draft?.name,
    );
    assert.ok(name);
    await shop.fill(name);
    await page
      .getByLabel("Заголовок", { exact: true })
      .fill("Подобрать по любимым джинсам");
    await page.getByLabel("Текст кнопки").fill("Сравнить посадку");
    await button("Цвет #12634E").click();
    await page.getByLabel("Единицы по умолчанию").selectOption("cm");
    await button("На телефоне").click();
    await page.locator(".preview-shell.phone").waitFor();
    page.once("dialog", (d) => d.dismiss());
    await visit("Команда");
    assert.equal(await shop.inputValue(), name);
    const dl = page.waitForEvent("download");
    await button("Скачать").click();
    const exported = await dl;
    const file = await exported.path();
    const body = JSON.parse(await readFile(file, "utf8"));
    assert.deepEqual(Object.keys(body), ["format", "theme"]);
    assert.equal(body.theme.name, name);
    assert.equal(body.theme.logo.width, 96);
    await button("Отменить").click();
    await page.getByLabel("Файл оформления").setInputFiles({
      name: "bad.json",
      mimeType: "application/json",
      buffer: Buffer.from(
        JSON.stringify({
          ...body,
          theme: { ...body.theme, privacy_url: "http://example.invalid" },
        }),
      ),
    });
    await page.getByText(/Для ссылок используйте HTTPS/).waitFor();
    await page.getByLabel("Файл оформления").setInputFiles(file);
    await page.getByText("96 × 96 пикселей").waitFor();
    assert.equal(await shop.inputValue(), name);
    await button("Сохранить черновик").click();
    await page.getByText("Сохранён", { exact: true }).waitFor();
    const stored = await api(route);
    assert.deepEqual(stored.live, before.live);
    assert.equal(stored.draft.name, name);
    assert.equal(stored.verified, false);
    await page.getByLabel("Код карточки", { exact: true }).fill("B-410-blue");
    await page.getByLabel("Пояс, сантиметры").fill("39");
    await page.getByLabel("Внутренний шов, сантиметры").fill("81");
    await accessibility();
    await shot("company-design");
    await button("Сравнить посадку").click();
    await page.getByText(/Проверено на сетке/).waitFor();
    await button("Выбрать W30/L32").click();
    await page.getByText(/Тестовый выбор · B410-30-32/).waitFor();
    await button("К подключению").click();
    await page.setViewportSize({ width: 390, height: 844 });
    const code = page.getByLabel("Готовый код");
    const selector = page.getByLabel(/^ID списка/);
    await code.waitFor();
    const copy = button("Скопировать код");
    await copy.waitFor();
    const warning = page.getByText(/Для списка и контейнера нужны разные ID/);
    await selector.fill('x" onclick=');
    await warning.waitFor();
    await code.waitFor({ state: "detached" });
    await copy.waitFor({ state: "detached" });
    await selector.fill("size-options");
    await warning.waitFor({ state: "detached" });
    await copy.waitFor();
    const src = await code.inputValue();
    assert.ok(src.includes(before.origin + "/public/embed.js"));
    assert.ok(src.includes('data-style="B-410-blue"'));
    assert.ok(src.includes('data-select="size-options"'));
    assert.ok(!src.includes("onclick="));
    assert.ok(!src.includes("token"));
    assert.equal((await publish("Опубликовать")).live.name, name);
    await accessibility();
    await shot("company-install");
    assert.ok(
      await page.evaluate(() => document.documentElement.scrollWidth <= 390),
    );
    const probe = button("Проверить подключение");
    const result = page.locator(".check-sites .site .pill");
    await probe.click();
    await result.first().waitFor();
    assert.equal(await result.first().textContent(), "Нет сеанса");
    const guest = await context.newPage();
    try {
      await guest.goto(origin + "/lab/card");
      await guest.getByText(name, { exact: true }).waitFor({ timeout: 6000 });
      assert.equal(
        await guest
          .locator("denim-guide .brandmark canvas")
          .evaluate((n) => n.width),
        96,
      );
      assert.equal(await guest.getByText("Обработка данных").count(), 0);
      assert.equal(
        await guest
          .locator("denim-guide .primary")
          .evaluate((n) => getComputedStyle(n).backgroundColor),
        "rgb(18, 99, 78)",
      );
      await probe.click();
      await page.getByText("Виджет открыт", { exact: true }).waitFor();
      await guest.getByLabel("Пояс, сантиметры").fill("39");
      await guest.getByLabel("Внутренний шов, сантиметры").fill("81");
      await guest
        .getByRole("button", { name: "Сравнить посадку", exact: true })
        .click();
      await guest.getByText("Ближе W30/L32").waitFor();
      await probe.click();
      await page.getByText("Сравнение выполнено", { exact: true }).waitFor();
      await accessibility();
      await shot("company-connection");
      const style = page.getByLabel("Код карточки из каталога");
      await style.fill("A-205");
      await result.first().waitFor({ state: "detached" });
      assert.ok((await code.inputValue()).includes('data-style="A-205"'));
      await probe.click();
      await result.first().waitFor();
      assert.equal(await result.first().textContent(), "Нет сеанса");
      await style.fill("B-410-blue");
      assert.ok(
        await page.evaluate(() => document.documentElement.scrollWidth <= 390),
      );
    } finally {
      await guest.close();
    }
    assert.equal((await publish("Приостановить")).visible, false);
    await probe.waitFor({ state: "detached" });
    assert.equal((await publish("Возобновить")).visible, true);
    await probe.click();
    await result.first().waitFor();
    assert.equal(await result.first().textContent(), "Нет сеанса");
    if (before.live) {
      const after = await publish("Вернуть предыдущую версию");
      assert.deepEqual(after.live, before.live);
      assert.deepEqual(after.draft, stored.draft);
    }
    console.log(
      "Company theme, safe logo, import/export, unsaved edits, live preview, copy, publication, mobile, guest card, connection check, pause, rollback and axe",
    );
  } finally {
    await api("/v1/session", "DELETE");
  }
}

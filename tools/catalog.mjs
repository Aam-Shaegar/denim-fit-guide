import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import { administrator } from "./embed.mjs";

export async function checkCatalog({
  page,
  context,
  origin,
  shot,
  accessibility,
}) {
  await page.setViewportSize({ width: 1366, height: 940 });
  const api = await administrator(context, origin);
  const path = "/v1/admin/catalog";
  const old = await api(path);
  const button = (name) => page.getByRole("button", { name, exact: true });
  const click = async (name) => button(name).click();
  const review = () => click("Проверить файл");
  const input = (name) => page.getByLabel(name, { exact: true });
  const file = async (text) =>
    input("Файл каталога").setInputFiles({
      name: "test.csv",
      mimeType: "text/csv",
      buffer: Buffer.from(text),
    });
  const width = async () =>
    assert.ok(
      await page.evaluate(
        () =>
          document.documentElement.scrollWidth <=
          document.documentElement.clientWidth,
      ),
    );
  try {
    await page.goto(origin + "/studio.html");
    await page.locator(".hero").waitFor();
    await page
      .getByRole("navigation")
      .getByRole("button", { name: "Каталог", exact: true })
      .click();
    await click("Загрузить CSV");
    await accessibility();
    await shot("catalog-start");
    await file("SKU;SKU\nx;x");
    await page.getByText(/^Проверьте заголовок/).waitFor();
    const download = page.waitForEvent("download");
    await click("Учебный пример");
    const text = await readFile(await (await download).path(), "utf8");
    assert.ok(text.includes("DEMO-30"));
    await file(text.replace("37,5", "-37"));
    await review();
    await page.getByText("Строка 2", { exact: true }).waitFor();
    assert.equal((await api(path)).version, old.version);
    assert.equal(await button("Применить каталог").count(), 0);
    await click("Другой файл");
    const data = text.replace(";Пояс;", ";По верхнему краю;");
    await file(data);
    const waist = input("Столбец · Ширина пояса");
    await waist.waitFor({ state: "attached" });
    if (!(await waist.evaluate((field) => field.closest("details").open)))
      await page
        .locator("summary")
        .filter({ hasText: "Обмеры и посадка" })
        .click();
    await waist.selectOption({ label: "По верхнему краю" });
    const method = input("Столбец · Методика");
    if (!(await method.evaluate((field) => field.closest("details").open)))
      await page
        .locator("summary")
        .filter({ hasText: "Проверка данных" })
        .click();
    await method.selectOption("common");
    assert.ok(await button("Проверить файл").isDisabled());
    await input("Общее значение · Методика").selectOption("flat_v1");
    await accessibility();
    await width();
    await shot("catalog-mapping");
    await review();
    await page.getByText("Ошибок нет", { exact: true }).waitFor();
    await page.setViewportSize({ width: 390, height: 844 });
    assert.ok(await button("Применить каталог").isDisabled());
    await page.getByRole("checkbox", { name: /Подтверждаю замену/ }).check();
    await accessibility();
    await width();
    await shot("catalog-review");
    await click("Применить каталог");
    await page
      .locator(`input[aria-label="Остаток DEMO-30"]:enabled`)
      .waitFor({ timeout: 22000 });
    const live = await api(path);
    assert.equal(live.total, 2);
    assert.notEqual(old.version, live.version);
    assert.ok(live.items.every((r) => r.style_id === "DEMO-blue"));
    await input("Поиск по каталогу").fill("DEMO-30");
    await click("Найти");
    await page.getByText("1 SKU", { exact: true }).waitFor();
    assert.equal(await input("Остаток DEMO-30").inputValue(), "3");
    await input("Остаток DEMO-30").fill("11");
    await click("Сохранить остатки · 1");
    await page.getByText("Остатки обновлены.", { exact: true }).waitFor();
    await click("Сбросить");
    await input("Остаток DEMO-29").waitFor();
    assert.equal(await input("Остаток DEMO-30").inputValue(), "11");
    await accessibility();
    await width();
    await shot("catalog-current");
    await click("Загрузить CSV");
    await file(data);
    await page.getByText(/Применены сохранённые настройки/).waitFor();
    await review();
    await page.getByText(/Обмеры совпали/).waitFor();
    page.once("dialog", (d) => d.accept());
    await click("Отменить загрузку");
    await click("Версии и задания");
    await click("Вернуть " + old.version);
    await click("Подтвердить возврат");
    await input("Остаток B410-30-32").waitFor();
    const after = await api(path);
    assert.equal(after.version, old.version);
    assert.deepEqual(after.items, old.items);
    await api(path + "/restore", "POST", {
      base: old.version,
      version: live.version,
    });
    const restored = await api(path);
    assert.equal(
      restored.items.find((row) => row.sku === "DEMO-30").quantity,
      11,
    );
    await api(path + "/restore", "POST", {
      base: live.version,
      version: old.version,
    });
    console.log(
      "Catalog CSV import, column rules, invalid row, preview, replacements, stock, filters, saved mapping, restore, mobile and axe",
    );
  } finally {
    const final = await api(path);
    if (!final.busy && old.version && old.version !== final.version)
      await api(path + "/restore", "POST", {
        base: final.version,
        version: old.version,
      });
    await api("/v1/session", "DELETE");
  }
}

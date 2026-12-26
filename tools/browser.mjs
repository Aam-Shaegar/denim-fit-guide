import { chromium, webkit } from "playwright";
import { AxeBuilder } from "@axe-core/playwright";
import assert from "node:assert/strict";
import { mkdir } from "node:fs/promises";
const origin = process.env.TF_STOREFRONT ?? "http://127.0.0.1:8741";
assert.match(origin, /^http:\/\/127\.0\.0\.1:\d+$/);
const output = process.env.TF_IMAGES ?? ".state/screens";
await mkdir(output, { recursive: true });
const engine = process.env.TF_ENGINE === "webkit" ? webkit : chromium;
const browser = await engine.launch({ headless: true });
try {
  const context = await browser.newContext({
    locale: "ru-RU",
    viewport: { width: 1366, height: 940 },
  });
  const page = await context.newPage();
  page.setDefaultTimeout(6000);
  const faults = [];
  page.on("pageerror", (err) => faults.push(err.message));
  const shot = async (label) => {
    await page.evaluate(() => document.fonts.ready);
    await page.screenshot({
      path: output + "/" + label + ".png",
      fullPage: true,
    });
  };
  const reset = async () =>
    assert.ok(
      (
        await context.request.post(origin + "/lab/scene/reset", {
          headers: { Origin: origin },
        })
      ).ok(),
    );
  const button = (name) => page.getByRole("button", { name, exact: true });
  const text = (name) => page.getByText(name, { exact: true });
  const run = async () => {
    await page.getByLabel("Пояс, сантиметры").fill("39");
    await page.getByLabel("Внутренний шов, сантиметры").fill("81");
    await button("Сравнить размеры").click();
  };
  async function accessibility() {
    const { violations } = await new AxeBuilder({ page })
      .withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"])
      .analyze();
    assert.deepEqual(
      violations.map((v) => [v.id, v.nodes.map((n) => n.target)]),
      [],
    );
  }
  await reset();
  await page.goto(origin);
  await page.locator("#fit h2").waitFor();
  await shot("store");
  await page.setViewportSize({ width: 390, height: 844 });
  await shot("mobile");
  await accessibility();
  await button("Как измерить").click();
  await button("Следующая мерка").click();
  await button("Как измерить").click();
  await button("in").click();
  await page.getByLabel("Пояс, дюймы").fill("15,35");
  await button("см").click();
  assert.equal(await page.getByLabel("Пояс, сантиметры").inputValue(), "38,99");
  await run();
  await text("Ближе W30/L32").waitFor();
  await text("Пояс шире на 0,5 см").waitFor();
  await text("Пояс уже на 1,5 см").waitFor();
  assert.equal(await text("Длина совпадает").count(), 2);
  assert.match(await page.locator(".details").innerText(), /Бёдра не оценены/);
  assert.ok(!(await page.locator(".box").innerText()).includes("%"));
  await shot("compare");
  await accessibility();
  console.log(
    "TF-01",
    engine.name(),
    "390px, +0.5 / -1.5, no confidence, keyboard and axe",
  );
  await page.locator("#scenes summary").click();
  await button("Обнулить W30").click();
  await text("Остаток W30 теперь равен нулю.").waitFor();
  await button("Выбрать W30/L32").click();
  await button("Сообщить о поступлении").click();
  await text("Подписка оформлена").waitFor();
  assert.equal(await page.locator("#sizes [aria-pressed=true]").count(), 0);
  assert.equal(await page.locator("#count").textContent(), "0");
  await shot("sold");
  console.log("TF-02 no substitution, native selection and cart unchanged");
  await button("Разница 2 мм").click();
  await text("W30/L32 снова в наличии.").waitFor();

  await page.getByLabel("Пояс, сантиметры").waitFor();
  await run();
  await text("Оба размера близки").waitFor();
  assert.match(await page.locator(".box").innerText(), /±0,5 см/);
  assert.equal(await page.locator(".pair").count(), 2);
  await shot("tied");
  console.log("TF-04 both choices within tolerance");
  await reset();
  await page.goto(origin);
  await page.getByLabel("Эталон").selectOption("A205-29-32");
  await page.getByLabel("Крой вашей пары").selectOption("wide");
  await page.getByLabel("Бёдра, сантиметры").fill("");
  await button("Сравнить размеры").click();
  await button("Продолжить без бёдер").click();
  await button("Выбрать W30/L32").click();
  await text("Выбран W30/L32.").waitFor();
  await page.setViewportSize({ width: 320, height: 780 });
  await page.addStyleTag({ content: "html{font-size:150%}" });
  assert.ok(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= innerWidth,
    ),
  );
  await button("Изменить мерки").click();
  await page.getByLabel("Пояс, сантиметры").fill("кг");
  await button("Сравнить размеры").click();
  await page.getByRole("alert").waitFor();
  await shot("large");
  await page.route("**/widget.js", (route) => route.abort());
  await page.route("**/v1/**", (route) => route.abort());
  await page.goto(origin + "/?widget=off");
  await button("W29/L32").focus();
  await page.keyboard.press("Enter");
  await button("Добавить в корзину").click();
  await text("W29/L32 в корзине.").waitFor();
  assert.equal(await page.locator("#count").textContent(), "1");
  await page.getByRole("button", { name: /Корзина 1/ }).click();
  assert.match(await page.locator("#items").innerText(), /W29\/L32/);
  console.log("TF-05 native basket without SDK or fit API");
  assert.deepEqual(faults, []);
  await reset();
} finally {
  await browser.close();
}

import { chromium, webkit } from "playwright";
import { checkCatalog } from "./catalog.mjs";
import { checkBranding } from "./branding.mjs";
import { checkOffice } from "./office.mjs";
import { checkEmbed } from "./embed.mjs";
import { AxeBuilder } from "@axe-core/playwright";
import assert from "node:assert/strict";
import { mkdir, readFile } from "node:fs/promises";
const origin = process.env.TF_STOREFRONT ?? "http://127.0.0.1:8741";
assert.match(origin, /^http:\/\/127\.0\.0\.1:\d+$/);
const output = process.env.TF_IMAGES ?? ".state/screens";
await mkdir(output, { recursive: true });
const engine = process.env.TF_ENGINE === "webkit" ? webkit : chromium;
const browser = await engine.launch({ headless: true });
let milestone = "launch";
try {
  const context = await browser.newContext({
    locale: "ru-RU",
    viewport: { width: 1366, height: 940 },
  });
  const page = await context.newPage();
  page.setDefaultTimeout(12000);
  const faults = [];
  page.on("pageerror", (err) => faults.push(err.message));
  const shot = async (label) => {
    milestone = label;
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
  const snippet = (await readFile("docs/integrations/widget.md", "utf8"))
    .split("```js\n")[1]
    .split("\n```")[0];
  await page.route("**/integration.js", (route) =>
    route.fulfill({ contentType: "text/javascript", body: snippet }),
  );
  const sequence = [];
  function record(request) {
    const path = new URL(request.url()).pathname;
    if (["/v1/visits", "/sdk.js", "/widget.js"].includes(path))
      sequence.push(path);
  }
  page.on("request", record);
  await page.goto(origin + "/?widget=off");
  const dispose = await page.evaluateHandle(async () => {
    const { connect } = await import("/integration.js");
    const reply = await fetch("/lab/session", { method: "POST" });
    if (!reply.ok) throw new Error("session");
    const target = document.querySelector("#fit");
    const shop = {
      manualSelection: new EventTarget(),
      rememberVisit(id) {
        target.dataset.assigned = String(id !== undefined);
      },
      select({ sku, decision }) {
        if (decision) target.dataset.selected = sku;
      },
      onTrackingError() {
        target.dataset.failed = "yes";
      },
    };
    return connect(target, await reply.json(), shop);
  });
  page.off("request", record);
  assert.equal(sequence[0], "/v1/visits");
  assert.equal(
    await page.locator("#fit").getAttribute("data-assigned"),
    "true",
  );
  await run();
  await button("Выбрать W30/L32").click();
  await page
    .locator('#fit[data-selected="B410-30-32"]')
    .waitFor({ state: "attached" });
  const closed = page.waitForResponse(
    (response) =>
      response.url() === origin + "/v1/session" &&
      response.request().method() === "DELETE",
  );
  await dispose.evaluate((close) => close());
  assert.equal((await closed).status(), 204);
  await dispose.dispose();
  assert.equal(await page.locator("#fit h2").count(), 0);
  await page.unrouteAll({ behavior: "wait" });
  console.log(
    "Documented widget example assigns before modules, selects W30 and revokes access",
  );
  for (const reason of ["blocked", "damaged"]) {
    const isolated = await browser.newPage({
      viewport: { width: 390, height: 844 },
    });
    isolated.setDefaultTimeout(5000);
    const errors = [];
    isolated.on("pageerror", (error) => errors.push(error.name));
    try {
      await isolated.addInitScript((action) => {
        if (action === "blocked") {
          Object.defineProperty(window, "localStorage", {
            get() {
              throw new DOMException("unavailable", "SecurityError");
            },
          });
        } else {
          localStorage.setItem("denim-cart", "{");
        }
      }, reason);
      await isolated.goto(origin);
      await isolated.waitForLoadState("load");
      assert.deepEqual(errors, []);
      await isolated.locator("#fit h2").waitFor();
      await isolated.locator('[data-sku="B410-29-32"]').click();
      await isolated.locator("#add").click();
      await isolated.getByText("W29/L32 в корзине.", { exact: true }).waitFor();
      await isolated.locator("#cart").click();
      assert.equal(await isolated.locator("#count").textContent(), "1");
      assert.match(await isolated.locator("#items").innerText(), /W29\/L32/);
      assert.match(
        await isolated.locator("#cart-notice").innerText(),
        reason === "blocked" ? /только до закрытия страницы/ : /прочитать/,
      );
      assert.deepEqual(errors, []);
    } finally {
      await isolated.close();
    }
  }
  console.log(
    "TF-05 manual selection and widget with unavailable or damaged storage",
  );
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
  let releaseStock;
  const pendingStock = new Promise((resolve) => (releaseStock = resolve));
  const stockPath = "**/v1/stock/B410-30-32";
  await page.route(stockPath, async (route) => {
    const response = await route.fetch();
    await pendingStock;
    await route.fulfill({ response });
  });
  const reading = page.waitForRequest("**/v1/stock/B410-30-32");
  await button("Выбрать W30/L32").click();
  await reading;
  await button("W29/L32").click();
  const done = page.waitForResponse(stockPath);
  releaseStock();
  await done;
  await page.unrouteAll({ behavior: "wait" });
  await page.waitForFunction(
    () =>
      !document.querySelector("#fit").shadowRoot.querySelector(".pair button")
        .disabled,
  );
  await page.evaluate(
    () =>
      new Promise((resolve) =>
        requestAnimationFrame(() => requestAnimationFrame(resolve)),
      ),
  );
  assert.equal(await button("W29/L32").getAttribute("aria-pressed"), "true");
  assert.equal(await button("W30/L32").getAttribute("aria-pressed"), "false");
  await page.goto(origin);
  await run();
  await text("Ближе W30/L32").waitFor();
  console.log("Late stock response preserves the manual W29 selection");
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
  const recommendationPath = "**/v1/recommendations";
  const replies = [];
  await page.route(recommendationPath, async (route) => {
    const response = await route.fetch();
    assert.ok(response.ok());
    replies.push({
      key: route.request().headers()["idempotency-key"],
      decision: (await response.json()).decision_id,
    });
    if (replies.length === 1) await route.abort("failed");
    else await route.fulfill({ response });
  });
  await run();
  await page.getByRole("alert").waitFor();
  await shot("lost");
  await button("Сравнить размеры").click();
  await text("Ближе W30/L32").waitFor();
  assert.equal(replies.length, 2);
  assert.ok(replies[0].key && replies[0].decision);
  assert.deepEqual(replies[0], replies[1]);
  await page.unrouteAll({ behavior: "wait" });
  await button("Изменить мерки").click();
  const slow = Promise.withResolvers();
  const recorded = Promise.withResolvers();
  const keys = [];
  await page.route(recommendationPath, async (route) => {
    keys.push(route.request().headers()["idempotency-key"]);
    const response = await route.fetch();
    if (keys.length === 1) {
      recorded.resolve();
      await slow.promise;
    }
    await route.fulfill({ response });
  });
  await button("Сравнить размеры").click();
  await recorded.promise;
  await page.getByLabel("Пояс, сантиметры").fill("37,5");
  await button("Сравнить размеры").click();
  await text("Ближе W29/L32").waitFor();
  slow.resolve();
  await page.unrouteAll({ behavior: "wait" });
  assert.equal(new Set([replies[0].key, ...keys]).size, 3);
  assert.equal(await text("Ближе W29/L32").count(), 1);
  console.log(
    "TF-06 lost reply replayed, fresh keys and late comparison ignored after edit",
  );
  await button("Изменить мерки").click();
  await page.getByLabel("Эталон").selectOption("A205-29-32");
  assert.equal(
    await page.getByLabel("Высота посадки, сантиметры").inputValue(),
    "27",
  );
  await page.getByLabel("Высота посадки, сантиметры").focus();
  await button("Как измерить").click();
  await shot("rise");
  await accessibility();
  await button("Как измерить").click();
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
  assert.equal(
    await page.getByLabel("Пояс, сантиметры").getAttribute("aria-invalid"),
    "true",
  );
  assert.ok(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= innerWidth,
    ),
  );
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
  await page.unrouteAll();
  await page.setViewportSize({ width: 1280, height: 910 });
  await page.goto(origin + "/portal.html?view=profile");
  await page.getByLabel("Сохранять мерки в профиле").check();
  await page.getByLabel("Разрешить обучение", { exact: false }).check();
  await button("Сохранить согласие").click();
  await page.getByLabel("Название").fill("Джинсы А");
  await page.getByLabel("Пояс, см", { exact: true }).fill("39");
  await page.getByLabel("Шов, см", { exact: true }).fill("81");
  await page.locator("input[name=rise]").fill("27");
  await page.locator("input[name=stretch]").fill("0");
  await button("Сохранить эталон").click();
  await text("Джинсы А").waitFor();
  await button("Исправить").click();
  assert.equal(await page.locator("input[name=rise]").inputValue(), "27");
  assert.equal(await page.locator("input[name=stretch]").inputValue(), "0");
  await page.getByLabel("Название").fill("Избранные");
  await button("Сохранить эталон").click();
  await text("Избранные").waitFor();
  await shot("profile");
  await accessibility();
  await page.goto(origin);
  await page.getByLabel("Эталон").selectOption({ label: "Избранные" });
  assert.equal(await page.getByLabel("Пояс, сантиметры").inputValue(), "39");
  assert.equal(
    await page.getByLabel("Растяжимость ткани, проценты").inputValue(),
    "0",
  );
  await button("Сравнить размеры").click();
  await text("Посадка +0,5 см").waitFor();
  assert.match(
    await page.locator(".details").innerText(),
    /Ткань тянется сильнее/,
  );
  const decision = (await page.locator(".details").innerText()).match(
    /d_[a-f0-9]+/,
  )[0];
  await button("Выбрать W30/L32").click();
  await text("Выбран W30/L32.").waitFor();
  await button("Добавить в корзину").click();
  await text("W30/L32 в корзине.").waitFor();
  await button("Корзина 2").click();
  await button("Провести выдачу на стенде").last().click();
  await page.locator("#fitting select[name=waist]").selectOption("fits");
  await page.locator("#fitting select[name=hip]").selectOption("tight");
  await page.locator("#fitting select[name=inseam]").selectOption("fits");
  await page.locator("#fitting input").check();
  await button("Записать оценку").click();
  await text("Оценка сохранена. Обмен связан с исходной парой.").waitFor();
  console.log("TF-08 signed purchase, delivery, feedback and linked exchange");
  await page.goto(origin + "/portal.html");
  const switchRole = async (role) =>
    page.getByLabel("Роль на локальном стенде").selectOption(role);
  await text("Контроль замеров").waitFor();
  await shot("quality");
  await accessibility();
  await switchRole("support");
  await page.getByLabel("Номер рекомендации").fill(decision);
  await button("Найти решение").click();
  await text("По меркам изделия (measurements)").first().waitFor();
  await text("Сравнение размеров (compare)").waitFor();
  const chooser = await page.locator("#lab-controls").boundingBox();
  const heading = await page
    .getByRole("heading", { name: "Диагностика" })
    .boundingBox();
  assert.ok(heading.y > chooser.y + chooser.height);
  assert.ok(Math.abs(heading.x - chooser.x) < 2);
  assert.doesNotMatch(
    await page.locator("dl").innerText(),
    /39 см|waist|inseam|delta/,
  );
  await shot("support");
  await accessibility();
  await page.getByLabel("Номер рекомендации").fill("d_missing");
  assert.equal(await page.locator("dl").count(), 0);
  await button("Найти решение").click();
  await page.getByRole("alert").waitFor();
  assert.equal(await page.locator("dl").count(), 0);
  await switchRole("analyst");
  await text("Маржа на посетителя").waitFor();
  await text("120 ₽").waitFor();
  await text("100 ₽").waitFor();
  await text("+20 ₽").waitFor();
  assert.match(
    await page.locator(".workspace table").innerText(),
    /Открытия\s+40\s+0/,
  );
  await shot("experiment");
  await accessibility();
  const file = page.waitForEvent("download");
  await button("Скачать агрегаты CSV").click();
  assert.equal((await file).suggestedFilename(), "experiment.csv");
  console.log(
    "TF-09 100+100 visitors, 40 opens, 120 vs 100 RUB, difference 20, CSV",
  );
  await switchRole("manager");
  await text("10 / 80").first().waitFor();
  await accessibility();
  await shot("returns");
  await page.getByLabel("Партия", { exact: true }).fill("B04");
  await button("Создать задание").click();
  await page.getByText(/Задание №/).waitFor();
  await switchRole("technologist");
  await page.getByLabel("Партия", { exact: true }).selectOption("B04");
  await page.getByLabel("Код партии", { exact: true }).fill("absent");
  await button("Найти").click();
  await page.getByText(/Замеров по этому запросу нет/).waitFor();
  await page.getByLabel("Код партии", { exact: true }).fill("B04");
  await page.getByLabel("SKU для сравнения сеток").fill("B410-29-32");
  await button("Найти").click();
  await button("B410-29-32").first().waitFor();
  await text("+18").first().waitFor();
  assert.equal(await button("B410-30-32").count(), 0);
  await accessibility();
  await shot("quality");
  page.once("dialog", (d) => d.accept());
  await button("Подтвердить обмер").first().click();
  await text("Обмер подтверждён.").waitFor();
  await button("Все партии").click();
  await page.getByLabel("Партия", { exact: true }).selectOption("B04");
  await button("B410-30-32").first().waitFor();
  console.log("Quality queue filters batch and SKU, empty state and reset");
  await switchRole("admin");
  await text("Управление магазином").waitFor();
  await page.getByLabel("Срок хранения", { exact: false }).fill("30");
  await button("Сохранить настройки").click();
  await text("Настройки сохранены.").waitFor();
  await text("Состояние сервисов").waitFor();
  await accessibility();
  await shot("admin");
  await page.goto(origin + "/portal.html?view=profile");
  await button("Удалить профиль и историю").click();
  await button("Подтвердить удаление").click();
  await text("Профиль закрыт, очистка началась.").waitFor();
  await page.reload();
  await text("Эталоны · 0").waitFor();
  assert.equal(
    await page.getByLabel("Сохранять мерки в профиле").isChecked(),
    false,
  );
  console.log(
    "TF-07 owner add/edit/reuse/delete, support projection, manager task, technologist, admin",
  );
  assert.deepEqual(faults, []);
  await reset();
  if (process.env.TF_PILOT === "1") {
    await page.goto(origin + "/portal.html");
    await switchRole("admin");
    await page.getByText("Спланировать сравнение", { exact: true }).click();
    for (const [name, value] of Object.entries({
      code: "lab-" + Date.now(),
      sd: "300",
      effect: "40",
      guard: "1",
      cost: "0.25",
    }))
      await page.locator('input[name="' + name + '"]').fill(value);
    page.once("dialog", (d) => d.accept());
    await button("Начать набор").click();
    await text("Эксперимент начат.").waitFor();
    await page.getByText(/план 883 посетителей/).waitFor();
    await shot("pilot");
    const arms = new Set();
    let assigned = 0;
    try {
      for (; assigned < 32 && arms.size < 2; assigned++) {
        const visitor = await browser.newContext({ locale: "ru-RU" });
        try {
          const sample = await visitor.newPage();
          sample.on("pageerror", (err) => faults.push(err.message));
          sample.setDefaultTimeout(6000);
          const observe = async () => {
            const visit = sample.waitForResponse("**/v1/visits");
            await sample.goto(origin);
            return (await visit).json();
          };
          const first = await observe();
          assert.ok(first.visit_id);
          assert.deepEqual(await observe(), first);
          if (!arms.has(first.enabled)) {
            if (first.enabled) {
              const opened = sample.waitForResponse("**/v1/visits/open");
              await sample.getByLabel("Пояс, сантиметры").focus();
              assert.equal((await opened).status(), 204);
            } else {
              await sample
                .locator("#fit[hidden]")
                .waitFor({ state: "attached" });
              await sample
                .getByRole("button", { name: "W29/L32", exact: true })
                .click();
              await sample
                .getByRole("button", { name: "Добавить в корзину" })
                .click();
              await sample
                .getByText("W29/L32 в корзине.", { exact: true })
                .waitFor();
            }
          }
          arms.add(first.enabled);
        } finally {
          await visitor.close();
        }
      }
      assert.equal(arms.size, 2);
    } finally {
      page.once("dialog", (d) => d.accept());
      await button("Завершить набор").click();
      await text("Набор завершён.").waitFor();
    }
    const report = page.waitForResponse("**/v1/analytics");
    await switchRole("analyst");
    const { experiment } = await (await report).json();
    assert.equal(experiment.state, "closed");
    assert.equal(experiment.arms.widget.opened, 1);
    assert.equal(
      experiment.arms.widget.visitors + experiment.arms.control.visitors,
      assigned,
    );
    assert.equal(experiment.eligible_for_review, false);
    await text("Масштабирование отложено").waitFor();
    await shot("pilot-stop");
    assert.deepEqual(faults, []);
    console.log(
      "Pilot UI start and stop, persistent assignment in both arms,",
      assigned,
      "unique visitors across",
      assigned * 2,
      "page views",
    );
  }
  milestone = "embed";
  await checkEmbed({ page, context, origin, shot, accessibility, reset });
  milestone = "office";
  await checkOffice({ page, context, origin, shot, accessibility });
  milestone = "company";
  await checkBranding({ page, context, origin, shot, accessibility });
  milestone = "catalog";
  await checkCatalog({ page, context, origin, shot, accessibility });
  assert.deepEqual(faults, []);
} catch (error) {
  if (process.env.GITHUB_ACTIONS === "true") {
    const at = String(error.stack).match(/tools[/]([a-z]+\.mjs):(\d+):/);
    const filename = at?.[1] ?? "browser.mjs";
    const line = at?.[2] ?? "1";
    const kind =
      error instanceof assert.AssertionError
        ? "assertion"
        : error.name === "TimeoutError"
          ? "timeout"
          : "browser";
    console.error(
      `::error file=tools/${filename},line=${line}::${engine.name()} ${kind} after ${milestone}`,
    );
    process.exitCode = 1;
  } else throw error;
} finally {
  await browser.close();
}

import assert from "node:assert/strict";

export async function administrator(context, origin) {
  const login = await context.request.post(origin + "/lab/staff/admin", {
    headers: { Origin: origin },
  });
  assert.equal(login.status(), 200);
  const credentials = await login.json();
  return async (path, method = "GET", data) => {
    const res = await context.request.fetch(origin + path, {
      method,
      data,
      headers: {
        Origin: origin,
        Authorization: "Bearer " + credentials.access_token,
      },
    });
    assert.ok(res.ok(), path + " HTTP " + res.status());
    if (res.status() === 204) return;
    return res.json();
  };
}

export async function checkEmbed({
  page,
  context,
  origin,
  shot,
  accessibility,
  reset,
}) {
  await reset();
  const api = await administrator(context, origin);
  const path = "/v1/admin/showcase";
  const state = await api(path);
  const base = state.origin;
  assert.match(base, /^http:\/\/127\.0\.0\.1:\d+$/);
  const theme = {
    name: "Деним",
    headline: "Сравнить посадку",
    button: "Проверить мерки",
    intro: "Возьмите джинсы, которые хорошо сидят.",
    accent: "#fde096",
    unit: "cm",
    rounded: 6,
  };
  const draft = await api(path, "PUT", { revision: state.revision, theme });
  assert.ok(
    (
      await api(path + "/preview", "POST", {
        revision: draft.revision,
        query: {
          style_id: "B-410-blue",
          reference: { waist_flat_cm: 39, inseam_cm: 81 },
        },
      })
    ).verified,
  );
  const live = await api(path + "/deploy", "POST", {
    revision: draft.revision,
    settings_revision: draft.settings_revision,
    action: "publish",
  });
  let product = origin + "/lab/card";
  const click = (name) =>
    page.getByRole("button", { name, exact: true }).click();
  async function compare() {
    await page.goto(product);
    await page.getByText("Деним", { exact: true }).waitFor();
    await page.getByLabel("Пояс, сантиметры").fill("39");
    await page.getByLabel("Внутренний шов, сантиметры").fill("81");
    await click("Проверить мерки");
    await page.getByText("Ближе W30/L32").waitFor();
  }
  await page.setViewportSize({ width: 390, height: 850 });
  await compare();
  await click("Выбрать W30/L32");
  await page.getByRole("button", { name: "Выбран W30/L32" }).waitFor();
  assert.equal(await page.locator("#size").inputValue(), "B410-30-32");
  assert.equal(await page.getByText("Обработка данных").count(), 0);
  await accessibility();
  await shot("guest");
  await click("Изменить мерки");
  await click("in");
  await click("Проверить мерки");
  await page.getByText("Пояс шире на 0,2 in").waitFor();
  await context.request.post(origin + "/lab/scene/empty", {
    headers: { Origin: origin },
  });
  await page.selectOption("#size", "B410-29-32");
  await click("Выбрать W30/L32");
  await page.getByText("W30/L32 закончился.", { exact: false }).waitFor();
  assert.equal(await page.locator("#size").inputValue(), "B410-29-32");
  assert.equal(
    await page.getByRole("button", { name: "Сообщить о поступлении" }).count(),
    0,
  );
  await reset();
  product += "?radio=true";
  await compare();
  await click("Выбрать W30/L32");
  await page.getByRole("button", { name: "Выбран W30/L32" }).waitFor();
  assert.ok(await page.getByLabel("W30", { exact: true }).isChecked());
  await page.getByLabel("W29", { exact: true }).check();
  await page.getByLabel("W30", { exact: true }).evaluate((input) => {
    input.disabled = true;
  });
  await click("Выбрать W30/L32");
  await page
    .getByText("Выберите этот размер вручную в карточке товара.")
    .waitFor();
  assert.ok(await page.getByLabel("W29", { exact: true }).isChecked());
  await api(path + "/deploy", "POST", {
    revision: live.revision,
    settings_revision: live.settings_revision,
    action: "pause",
  });
  const closed = page.waitForResponse(
    (r) => r.url() === base + "/embed/start" && r.request().method() === "POST",
  );
  await page.goto(product);
  assert.equal((await closed).status(), 403);
  assert.equal(await page.getByText("Сравнить посадку").count(), 0);
  assert.ok(await page.getByLabel("W29", { exact: true }).isChecked());
  await api("/v1/session", "DELETE");
  console.log(
    "Guest widget on a separate origin, theme, inches, selection, out of stock, pause and axe",
  );
}

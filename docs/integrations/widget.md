# Виджет в карточке товара

Для обычного списка размеров и сравнения без профиля и модели доступна [вставка одним тегом](embed.md). Ниже описана полная интеграция через сервер магазина.

Для TypeScript перейдите в каталог проекта магазина с собственным package.json. Установите готовую сборку как локальный пакет `npm install --prefix . --install-links /путь/к/dist/client`. Доступны `DenimClient` и типы `Session`, `Shop` из `denim-fit-guide-client`, функция `mount` из `denim-fit-guide-client/widget` и `renderPortal` из `denim-fit-guide-client/portal`. Обе функции возвращают операцию для удаления интерфейса при закрытии страницы. См. [подключение и завершение сеанса](../../tools/consumer.ts). Сборка включает необходимые библиотеки отображения.

При подключении без сборщика используйте локальные widget.js и sdk.js как ES-модули. В контейнере будет Shadow DOM. Запросите сессию через собственный сервер, который сам определяет посетителя и витрину. Передавайте доверенный style и список эталонов из GET /v1/grid/{style}. Единицы эталонов для клиента — сантиметры. Самостоятельный вызов API допускается и без виджета.

```js
export async function connect(target, session, shop) {
  const request = (path, method) => fetch(path, {
    method,
    headers: { Authorization: "Bearer " + session.access_token },
    signal: AbortSignal.timeout(3500)
  })
  const close = async () => {
    const response = await request("/v1/session", "DELETE")
    if (!response.ok && ![401, 403].includes(response.status)) throw new Error("session")
  }
  try {
    const response = await request("/v1/visits", "POST")
    if (!response.ok) throw new Error("visit")
    const visit = await response.json()
    shop.rememberVisit(visit.visit_id)
    if (!visit.enabled) return close
    const [{ DenimClient }, { mount }] = await Promise.all([
      import("./sdk.js"), import("./widget.js")
    ])
    const client = new DenimClient(session)
    const opened = () => client.send("/v1/visits/open", "POST").catch(shop.onTrackingError)
    const unmount = mount(target, {
      style: "B-410-blue",
      session,
      client,
      manualSelection: shop.manualSelection,
      onSelectSku: (sku, decision) => shop.select({sku, decision}),
      onSubscribe: sku => shop.watch(sku),
      onManual: () => shop.focusSizes()
    })
    if (visit.visit_id) target.addEventListener("focusin", opened, {once: true})
    return async () => {
      target.removeEventListener("focusin", opened)
      unmount()
      await close()
    }
  } catch (error) {
    await close().catch(shop.onTrackingError)
    throw error
  }
}
```

Поместите модуль примера рядом с sdk.js и widget.js. Передайте пустой элемент target, сессию и методы магазина. rememberVisit получает строку назначения либо null вне опыта. select получает объект с выбранным SKU и номером решения, watch возвращает Promise, focusSizes переводит фокус к ручному выбору. onTrackingError обрабатывает отказ регистрации без вывода секретов. Если connect завершился ошибкой, оставьте штатную покупку. При снятии карточки вызовите возвращённую асинхронную функцию.

Для эксперимента на каждой подходящей карточке перед загрузкой виджета получите назначение. Лучше вызывать POST /v1/visits из независимой части витрины, как в web/shop.ts, чтобы сбой загрузки модуля не менял состав групп. Сохраните visit_id и при ручном выборе в контроле. При ошибке назначения оставьте штатную сетку, восстановите соединение и повторите с тем же посетителем. У счётчика открытий отдельный запрос. Ключ владельца должен быть стабилен на протяжении плана.

Держите штатный выбор и корзину вне модуля и вне его контейнера. Callback меняет только выбор. При ручном изменении уберите прежний decision_id. При оформлении перепроверьте выбранный SKU и передайте связанный идентификатор в событии покупки. Подписку исполняет магазин. На локальной витрине она хранится в браузере, уведомление показывается при следующей загрузке после пополнения.

При редактировании формы предыдущий запрос отменяется, новый получает свежий ключ. Срок одного запроса клиента 3,5 секунды. Повтор без правок сохраняет ключ. Если сервер отвечает ошибкой, остаётся ручной выбор. Перезапрашивайте сессию после истечения срока. Встраивайте страницу через HTTPS, ограничьте источники скриптов и модулей своим origin, настройте прокси на /v1. Не встраивайте /lab в боевую среду.

Если магазин меняет активный SKU вне виджета, передайте свой EventTarget как manualSelection. При каждом таком выборе отправляйте через него new Event("change"). Это отменяет ожидающий выбор по остатку. При возврате виджета в onSelectSku событие не требуется. На витрине это делает choose в web/shop.ts. Нативная покупка проверяет, не изменился ли выбор между нажатием и ответом сервера.

Эталон принимает пояс waist и шов inseam в сантиметрах, необязательные hip и rise в сантиметрах, крой cut и растяжимость stretch в целых процентах по паспорту ткани. Значение 0 означает отсутствие растяжимости. Пропущенное значение означает, что показатель не известен. В GET /v1/grid и GET /v1/profile длины указаны в миллиметрах, делите их на 10 при построении списка. Переключение см и дюймов выполняет клиент, по API передаются сантиметры.

При явном выходе дождитесь ответа DELETE /v1/session и удалите локальные ссылки на токен. Уход со страницы ненадёжен при потере сети или закрытии процесса браузера. В лаборатории pagehide вызывает удаление с keepalive и при доступном ответе проверяет статус. Ошибка даёт общее предупреждение без токена и адреса. Доступ сервера ограничен временем жизни сессии, worker удаляет истёкшие записи вместе с кэшем. Восстановление страницы из кэша истории инициирует новую загрузку.

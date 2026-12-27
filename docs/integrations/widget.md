# Виджет в карточке товара

Подключайте локальные widget.js и sdk.js как ES-модули. В контейнере будет Shadow DOM. Запросите сессию через собственный сервер, который сам определяет посетителя и витрину. Передавайте доверенный style и список эталонов из GET /v1/grid/{style}. Единицы эталонов для клиента — сантиметры. Самостоятельный вызов API допускается и без виджета.

```js
import { DenimClient } from "./sdk.js"
import { mount } from "./widget.js"

export async function connect(target, session, shop) {
  const client = new DenimClient(session)
  const visit = await client.send("/v1/visits", "POST")
  shop.rememberVisit(visit.visit_id)
  if (!visit.enabled) return () => client.close()
  const opened = () => client.send("/v1/visits/open", "POST").catch(shop.onTrackingError)
  if (visit.visit_id) target.addEventListener("focusin", opened, {once: true})
  const unmount = mount(target, {
    style: "B-410-blue",
    session,
    client,
    onSelectSku: (sku, decision) => shop.select({sku, decision}),
    onSubscribe: sku => shop.watch(sku),
    onManual: () => shop.focusSizes()
  })
  return async () => {
    target.removeEventListener("focusin", opened)
    unmount()
    await client.close()
  }
}
```

Для эксперимента на каждой подходящей карточке перед загрузкой виджета получите назначение. Лучше вызывать POST /v1/visits из независимой части витрины, как в web/shop.ts, чтобы сбой загрузки модуля не менял состав групп. Сохраните visit_id и при ручном выборе в контроле. При ошибке назначения оставьте штатную сетку, восстановите соединение и повторите с тем же посетителем. У счётчика открытий отдельный запрос. Ключ владельца должен быть стабилен на протяжении плана.

Держите штатный выбор и корзину вне модуля и вне его контейнера. Callback меняет только выбор. При ручном изменении уберите прежний decision_id. При оформлении перепроверьте выбранный SKU и передайте связанный идентификатор в событии покупки. Подписку исполняет магазин. На локальной витрине она хранится в браузере, уведомление показывается при следующей загрузке после пополнения.

При редактировании формы предыдущий запрос отменяется, новый получает свежий ключ. Срок одного запроса клиента 3,5 секунды. Повтор без правок сохраняет ключ. Если сервер отвечает ошибкой, остаётся ручной выбор. Перезапрашивайте сессию после истечения срока. Встраивайте страницу через HTTPS, ограничьте источники скриптов и модулей своим origin, настройте прокси на /v1. Не встраивайте /lab в боевую среду.

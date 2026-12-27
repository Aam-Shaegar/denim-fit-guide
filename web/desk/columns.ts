import { InputError, type Model } from "./ui.js";
import { download } from "./theme.js";

export const inventoryPath = "/v1/admin/catalog";
export type Mapping = Model["Mapping"];

type Field = {
  key: string;
  label: string;
  help: string;
  optional?: boolean;
  onlyColumn?: boolean;
  options?: [string, string][];
};
export const groups: { label: string; fields: Field[] }[] = [
  {
    label: "Товары",
    fields: [
      {
        key: "sku",
        label: "Артикул варианта",
        help: "Уникальный SKU, как на сайте",
        onlyColumn: true,
      },
      {
        key: "style_id",
        label: "Код карточки",
        help: "Один бренд и цвет на код",
      },
      { key: "size", label: "Размер", help: "Маркировка на изделии" },
      { key: "color", label: "Цвет", help: "Цвет или его код" },
      { key: "brand", label: "Бренд", help: "Название марки" },
      { key: "batch", label: "Партия", help: "Идентификатор поставки" },
      { key: "scale", label: "Размерная сетка", help: "Например, W/L" },
      { key: "region", label: "Регион", help: "Например, US или EU" },
      {
        key: "quantity",
        label: "Остаток",
        help: "От 0 до 1 000 000, пустая ячейка сохраняет остаток",
        onlyColumn: true,
        optional: true,
      },
    ],
  },
  {
    label: "Обмеры и посадка",
    fields: [
      {
        key: "waist",
        label: "Ширина пояса",
        help: "По верхнему краю, от края до края",
        onlyColumn: true,
      },
      {
        key: "inseam",
        label: "Внутренний шов",
        help: "От пересечения швов до низа",
        onlyColumn: true,
      },
      {
        key: "unit",
        label: "Единицы",
        help: "Единицы всех длин",
        options: [
          ["cm", "Сантиметры"],
          ["mm", "Миллиметры"],
          ["in", "Дюймы"],
        ],
      },
      {
        key: "cut",
        label: "Крой",
        help: "Прямой, зауженный, узкий или широкий",
        options: [
          ["straight", "Прямой"],
          ["tapered", "Зауженный"],
          ["slim", "Узкий"],
          ["wide", "Широкий"],
        ],
      },
      {
        key: "hip",
        label: "Ширина бёдер",
        help: "На 20 см ниже пояса",
        optional: true,
      },
      {
        key: "rise",
        label: "Высота посадки",
        help: "Спереди от швов до верха",
        optional: true,
      },
      {
        key: "stretch",
        label: "Растяжимость",
        help: "Процент от 0 до 100",
        optional: true,
      },
    ],
  },
  {
    label: "Проверка данных",
    fields: [
      {
        key: "method",
        label: "Методика",
        help: "Только для разложенной вещи",
        options: [["flat_v1", "На плоскости · flat_v1"]],
      },
      { key: "source", label: "Источник", help: "Откуда получены обмеры" },
      {
        key: "tolerance_mm",
        label: "Допуск, мм",
        help: "Погрешность от 0 до 50 мм",
      },
      {
        key: "valid_from",
        label: "Действуют с",
        help: "Включительно, ГГГГ-ММ-ДД",
      },
      {
        key: "valid_until",
        label: "Действуют до",
        help: "Исключительно, ГГГГ-ММ-ДД",
      },
    ],
  },
];
const fields = groups.flatMap((g) => g.fields);

export function bindings(mapping: Mapping) {
  const used = Object.values(mapping.columns);
  const duplicated = used.filter((col, i) => used.indexOf(col) !== i);
  const invalid = fields.filter(
    (f) =>
      (Object.hasOwn(mapping.constants, f.key) &&
        !mapping.constants[f.key].trim()) ||
      (mapping.columns[f.key]
        ? duplicated.includes(mapping.columns[f.key])
        : !f.optional && !mapping.constants[f.key]?.trim()),
  );
  return { duplicates: new Set(duplicated), invalid };
}
export function csvTemplate(demo: boolean) {
  const titles = [
    "Артикул",
    "Модель",
    "Цвет",
    "Партия",
    "Размер",
    "Бренд",
    "Шкала",
    "Регион",
    "Крой",
    "Растяжимость",
    "Пояс",
    "Внутренний шов",
    "Бёдра",
    "Высота посадки",
    "Единицы",
    "Методика",
    "Источник",
    "Допуск мм",
    "Действует с",
    "Действует до",
    "Остаток",
  ];
  const lines = [titles.join(";")];
  if (demo)
    for (const [size, waist, hip, quantity] of [
      [29, "37,5", 48, 6],
      [30, "39,5", 50, 3],
    ]) {
      lines.push(
        [
          "DEMO-" + size,
          "DEMO-blue",
          "Синий",
          "DEMO",
          "W" + size + "/L32",
          "Учебный пример",
          "W/L",
          "US",
          "Прямой",
          2,
          waist,
          81,
          hip,
          27,
          "см",
          "flat_v1",
          "Учебные значения",
          5,
          "2020-01-01",
          "2099-01-01",
          quantity,
        ].join(";"),
      );
    }
  download(
    demo ? "denim-example.csv" : "denim-catalog.csv",
    "\ufeff" + lines.join("\r\n") + "\r\n",
    "text/csv;charset=utf-8",
  );
}
export async function filePayload(file: File) {
  if (file.size > 3450000 || file.size < 4)
    throw new InputError("Нужен непустой CSV до 3 450 000 байт.");
  const data = new Uint8Array(await file.arrayBuffer());
  let raw = "";
  for (let i = 0; i < data.length; i += 16384)
    raw += String.fromCharCode(...data.subarray(i, i + 16384));
  return btoa(raw);
}
const reasons: Record<string, string> = {
  unit: "Для длин допустимы только см, мм или дюймы.",
  columns: "Проверьте число ячеек, длину текста и разделители.",
  invalid_value: "Проверьте даты, целые значения допуска и растяжимости.",
  interval: "Дата окончания должна быть позже начала.",
  date: "Укажите обе даты в формате ГГГГ-ММ-ДД.",
  inactive:
    "Обмеры должны действовать на сегодня. Дата окончания в срок не входит.",
  duplicate: "Повтор артикула или сочетания модели, цвета, партии и размера.",
  ambiguous_style: "В одной карточке встретились разные бренды или цвета.",
  sku: "Укажите уникальный артикул до 80 символов. Допустимы латиница, цифры, точка, дефис и подчёркивание.",
  style_id:
    "Проверьте код карточки. Допустимы латиница, цифры, точка, дефис и подчёркивание.",
  length:
    "Проверьте, что длины больше нуля и не превышают 200 см после пересчёта.",
  quantity:
    "Остаток должен быть целым числом от 0 до 1 000 000 или пустой ячейкой.",
  missing_label: "Проверьте бренд, регион и название сетки.",
  missing_key: "Заполните партию, цвет и размер.",
  method: "Проверьте плоский обмер и обозначьте методику flat_v1.",
  tolerance: "Укажите целую погрешность в миллиметрах от 0 до 50.",
  stretch: "Укажите растяжимость от 0 до 100.",
  cut: "Нужен прямой, узкий, зауженный или широкий крой.",
  source: "Укажите источник обмеров.",
  empty: "Нет пригодных записей.",
};
export const reason = (code: string) =>
  reasons[code] ?? "Проверьте данные в файле · " + code;
export const lengthInCm = (mm: number) => (mm / 10).toLocaleString("ru-RU");

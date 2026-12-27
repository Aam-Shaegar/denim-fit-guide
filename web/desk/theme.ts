import type { Theme, Logo } from "../brand.js";
import { InputError } from "./ui.js";

export const initial: Theme = {
  name: "",
  headline: "Какой размер выбрать?",
  intro: "Сравните посадку с джинсами, которые вам подходят.",
  button: "Сравнить размеры",
  accent: "#214CA9",
  rounded: 14,
  unit: "cm",
  support_url: null,
  privacy_url: null,
  logo: null,
};
export const hex = /^#[\da-fA-F]{6}$/;
export const identifier = /^[a-zA-Z0-9_.-]{1,80}$/;
const format = "denim-theme-v1";

export function link(value: unknown) {
  if (value == null || value === "") return null;
  try {
    if (
      typeof value !== "string" ||
      value.length > 400 ||
      /[\s\\?]/.test(value)
    )
      throw new Error();
    const url = new URL(value);
    if (
      url.protocol !== "https:" ||
      !value.startsWith("https://") ||
      url.username ||
      url.password ||
      url.search ||
      url.port === "0" ||
      url.href.length > 400
    )
      throw new Error();
    return url.href;
  } catch {
    throw new InputError(
      "Для ссылок используйте HTTPS без логина, пароля и параметров запроса.",
    );
  }
}

function checkedLogo(logo: Logo | null | undefined) {
  if (logo == null) return null;
  const { width, height, pixels } = logo;
  try {
    if (
      !Number.isInteger(width) ||
      width < 1 ||
      width > 256 ||
      !Number.isInteger(height) ||
      height < 1 ||
      height > 96 ||
      typeof pixels !== "string" ||
      pixels.length > 131072
    )
      throw new Error();
    const raw = atob(pixels);
    if (raw.length !== width * height * 4 || btoa(raw) !== pixels)
      throw new Error();
    return { width, height, pixels };
  } catch {
    throw new InputError(
      "Логотип повреждён. Добавьте исходное изображение заново.",
    );
  }
}

export function checked(theme: Theme): Theme {
  for (const [field, limit] of [
    [theme.name, 64],
    [theme.button, 40],
    [theme.intro, 200],
    [theme.headline, 64],
  ] as const) {
    if (
      typeof field !== "string" ||
      !field.trim() ||
      /[\p{C}\p{Zl}\p{Zp}]/u.test(field) ||
      field.length > limit
    )
      throw new InputError(
        "Заполните название, заголовок, пояснение и текст кнопки в пределах указанной длины.",
      );
  }
  if (typeof theme.accent !== "string" || !hex.test(theme.accent))
    throw new InputError("Введите цвет в виде #214CA9.");
  if (
    !Number.isInteger(theme.rounded) ||
    theme.rounded < 0 ||
    theme.rounded > 28 ||
    !["cm", "in"].includes(theme.unit)
  )
    throw new InputError("Проверьте скругление и единицы измерения.");
  return {
    name: theme.name.trim(),
    headline: theme.headline.trim(),
    intro: theme.intro.trim(),
    button: theme.button.trim(),
    accent: theme.accent,
    rounded: theme.rounded,
    unit: theme.unit,
    support_url: link(theme.support_url),
    privacy_url: link(theme.privacy_url),
    logo: checkedLogo(theme.logo),
  };
}

export function restore(raw: string): Theme {
  try {
    const data = JSON.parse(raw);
    if (
      data?.format !== format ||
      !data.theme ||
      typeof data.theme !== "object"
    )
      throw new Error();
    return checked(data.theme);
  } catch (error) {
    if (error instanceof InputError) throw error;
    throw new InputError("Выберите JSON-файл оформления из кабинета.");
  }
}

export function download(name: string, content: string, type: string) {
  const blob = new Blob([content], { type });
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  a.download = name;
  document.body.append(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(a.href), 10000);
}

export function exportTheme(theme: Theme) {
  download(
    "denim-theme.json",
    JSON.stringify({ format, theme: checked(theme) }, null, 2),
    "application/json",
  );
}

export function equivalent(first: Theme | null, second: Theme | null) {
  if (!first || !second) return first === second;
  return (Object.keys(initial) as (keyof Theme)[]).every((k) =>
    k === "logo"
      ? first.logo?.pixels === second.logo?.pixels &&
        first.logo?.width === second.logo?.width &&
        first.logo?.height === second.logo?.height
      : (first[k] ?? "") === (second[k] ?? ""),
  );
}

export async function picture(file: File): Promise<Logo> {
  if (
    !["image/png", "image/jpeg", "image/webp"].includes(file.type) ||
    !file.size ||
    file.size > 2 * 1024 * 1024
  )
    throw new InputError("Выберите PNG, JPEG или WebP размером до 2 МБ.");
  let image: ImageBitmap | undefined;
  try {
    const bytes = new Uint8Array(await file.slice(0, 12).arrayBuffer());
    const signature = String.fromCharCode(...bytes);
    if (!(
      signature.startsWith("\x89PNG\r\n\x1a\n") ||
      signature.startsWith("\xff\xd8\xff") ||
      (signature.startsWith("RIFF") && signature.endsWith("WEBP"))
    ))
      throw new Error();
    image = await createImageBitmap(file);
    const { width: w, height: h } = image;
    if (!w || !h || w * h > 8000000 || w > 8192 || h > 8192)
      throw new InputError("Уменьшите логотип до 8 мегапикселей.");
    const scale = Math.min(1, 256 / w, 96 / h);
    const canvas = document.createElement("canvas");
    const width = (canvas.width = Math.max(1, Math.round(w * scale)));
    const height = (canvas.height = Math.max(1, Math.round(h * scale)));
    const ctx = canvas.getContext("2d");
    if (!ctx) throw new Error();
    ctx.imageSmoothingQuality = "high";
    ctx.drawImage(image, 0, 0, width, height);
    const raw = ctx.getImageData(0, 0, width, height).data;
    let data = "";
    for (let i = 0; i < raw.length; i += 4096)
      data += String.fromCharCode(...raw.subarray(i, i + 4096));
    return { width, height, pixels: btoa(data) };
  } catch (error) {
    if (error instanceof InputError) throw error;
    throw new InputError("Не удалось открыть логотип. Проверьте изображение.");
  } finally {
    image?.close();
  }
}

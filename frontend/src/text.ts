import { ApiError, type Domain } from "./api";

const integer = new Intl.NumberFormat("fa-IR", { maximumFractionDigits: 0 });
const percentage = new Intl.NumberFormat("fa-IR", { style: "percent", maximumFractionDigits: 0 });
// Days from the API are plain calendar dates, so they are formatted in UTC.
const shortDay = new Intl.DateTimeFormat("fa-IR", {
  day: "numeric",
  month: "long",
  timeZone: "UTC",
});

export const number = (value: number) => integer.format(value);
export const percent = (value: number) => percentage.format(value);
export const day = (isoDate: string) => shortDay.format(new Date(isoDate));

const MINUTE = 60_000;
const HOUR = 60 * MINUTE;
const DAY = 24 * HOUR;

export function duration(ms: number): string {
  if (ms < HOUR) return `${number(Math.max(1, Math.ceil(ms / MINUTE)))} دقیقه`;
  if (ms < DAY) return `${number(Math.round(ms / HOUR))} ساعت`;
  if (ms < 60 * DAY) return `${number(Math.round(ms / DAY))} روز`;
  if (ms < 730 * DAY) return `${number(Math.round(ms / (30.4 * DAY)))} ماه`;
  return `${number(Math.round(ms / (365 * DAY)))} سال`;
}

export const DOMAINS: Record<Domain, string> = {
  language: "زبان انگلیسی",
  science: "علوم اعصاب و متون علمی",
  programming: "برنامه‌نویسی",
  math: "ریاضیات",
};

const ROW_REASONS: Record<string, string> = {
  missing_prompt: "سؤال ندارد",
  missing_answer: "پاسخ ندارد",
  image_in_prompt: "سؤالش تصویر دارد و تصویر هنوز پشتیبانی نمی‌شود",
  too_long: "متنش از ۵۰۰۰ نویسه بیشتر است",
};
export const rowReason = (reason: string) => ROW_REASONS[reason] ?? reason;

/** Keeps Latin text from reordering the Persian punctuation around it. */
const latin = (text: string) => `\u2068${text}\u2069`;

const ERRORS: Record<string, string> = {
  network: "به سرور وصل نشد. اتصال را بررسی کنید و دوباره بفرستید.",
  archive_not_supported:
    `این فایل فشرده است. در Anki از مسیر ${latin("File › Export")} گزینه‌ی «${latin("Notes in Plain Text")}» را انتخاب کنید و فایل txt را بفرستید.`,
  not_utf8: "کدگذاری فایل UTF-8 نیست. آن را با کدگذاری UTF-8 دوباره ذخیره کنید.",
  not_text: "این فایل متنی نیست. فایل CSV یا خروجی متنی Anki بفرستید.",
  unknown_separator: "جداکننده‌ی نوشته‌شده در ابتدای فایل Anki شناخته نشد.",
  too_many_items: "فایل بیش از ۲۰٬۰۰۰ کارت دارد. آن را به چند فایل تقسیم کنید.",
  empty: "فایل خالی است.",
  file_too_large: "حجم فایل از ۱۰ مگابایت بیشتر است.",
};

export function errorText(error: unknown): string {
  if (!(error instanceof ApiError)) return "خطای پیش‌بینی‌نشده در برنامه رخ داد.";
  if (error.code === "malformed")
    return `ساختار فایل نزدیک خط ${number(error.line ?? 1)} خراب است؛ معمولاً یک علامت نقل‌قول بسته نشده.`;
  if (error.code === "no_valid_rows")
    return `هیچ کارت قابل استفاده‌ای پیدا نشد. خط ${number(error.line ?? 1)}: ${rowReason(error.reason ?? "")}.`;
  return ERRORS[error.code] ?? "سرور نتوانست درخواست را انجام دهد. دوباره تلاش کنید.";
}

import { readFileSync } from "node:fs";
import { expect, test } from "@playwright/test";

const PDF = readFileSync(new URL("../../tests/fixtures/neuron.pdf", import.meta.url));
const QUOTE = "Sodium channels open first, which depolarizes the membrane";

const question = (changes: object) => ({
  concept: "Action potential",
  type: "cloze",
  prompt: "[…] channels open first.",
  answer: "Sodium",
  choices: [],
  accepted_answers: ["Na"],
  explanation: "Sodium enters the cell.",
  page: 2,
  quote: QUOTE,
  ...changes,
});
const REPLY = JSON.stringify({
  concepts: [
    { name: "Neuron", description: "A cell", prerequisites: [] },
    { name: "Action potential", description: "A spike", prerequisites: ["Neuron"] },
  ],
  questions: [
    question({}),
    question({
      type: "multiple_choice",
      prompt: "What opens first?",
      answer: "Sodium channels",
      choices: ["Sodium channels", "Potassium channels", "Calcium channels", "Chloride channels"],
      accepted_answers: [],
    }),
    question({ prompt: "[…] is an unclear question." }),
    question({ prompt: "[…] is invented.", quote: "This sentence is not in the file" }),
  ],
});

test("make questions from a PDF by hand, approve them and review one", async ({ page }) => {
  await page.goto("/#documents");
  await page.getByLabel("فایل").setInputFiles({
    name: "neuron.pdf",
    mimeType: "application/pdf",
    buffer: PDF,
  });
  await page.getByLabel("نام دسته").fill("از کتاب");
  await page.getByLabel("حوزه").selectOption("science");
  await page.getByRole("button", { name: "اضافه کردن فایل" }).click();

  await expect(page.getByRole("heading", { name: "neuron.pdf" })).toBeVisible();
  await expect(page.getByText("کلید API تنظیم نشده است.")).toBeVisible();
  await page.getByRole("button", { name: "آماده کردن درخواست" }).click();

  const download = page.waitForEvent("download");
  await page.getByRole("link", { name: /دانلود/ }).click();
  expect((await download).suggestedFilename()).toMatch(/\.pdf$/);
  await page.getByText("دیدن متن درخواست").click();
  await expect(page.locator("pre")).toContainText("JSON Schema");

  // A reply cut short can be pasted again.
  await page.getByLabel("پاسخ چت").fill(REPLY.slice(0, 300));
  await page.getByRole("button", { name: "بررسی پاسخ" }).click();
  await expect(page.getByRole("alert")).toContainText("سؤالی پیدا نشد");
  await page.getByLabel("پاسخ چت").fill("Here it is:\n```json\n" + REPLY + "\n```");
  await page.getByRole("button", { name: "بررسی پاسخ" }).click();

  // The invented quote was rejected without asking.
  await expect(page.getByRole("heading", { name: "۳ سؤال منتظر تأیید" })).toBeVisible();
  await expect(page.locator("blockquote")).toHaveText(QUOTE);
  await expect(page.getByRole("img", { name: "صفحه‌ی ۲" })).toBeVisible();
  await page.getByRole("button", { name: "حذف پیش‌نیاز" }).click();
  await expect(page.getByRole("heading", { name: "پیش‌نیازها" })).toBeHidden();

  await page.getByRole("button", { name: "ویرایش" }).click();
  await page.getByRole("textbox", { name: "سؤال", exact: true }).fill("[…] channels open before the others.");
  await page.getByRole("button", { name: "ذخیره" }).click();
  await expect(page.getByText("ویرایش‌شده")).toBeVisible();
  await page.getByRole("button", { name: "تأیید", exact: true }).click();
  await expect(page.getByText("What opens first?")).toBeVisible();
  await page.getByRole("button", { name: "تأیید", exact: true }).click();
  await expect(page.getByText("is an unclear question")).toBeVisible();
  await page.getByRole("button", { name: "رد", exact: true }).click();
  await page.getByRole("button", { name: "مبهم است" }).click();
  await expect(page.getByRole("heading", { name: "بررسی تمام شد" })).toBeVisible();
  await expect(page.getByText("سؤال‌های ردشده (۲)")).toBeVisible();

  await page.getByRole("link", { name: "شروع مرور" }).click();
  await expect(page.getByText("channels open before the others")).toBeVisible();
  await page.getByRole("textbox").fill("na");
  await page.keyboard.press("Enter");
  await expect(page.getByText("Sodium enters the cell.")).toBeVisible();
  await page.getByText("منبع: صفحه‌ی ۲").click();
  await expect(page.getByRole("img", { name: "صفحه‌ی ۲" })).toBeVisible();
  await page.getByRole("button", { name: "خوب" }).click();
  await expect(page.getByText("What opens first?")).toBeVisible();

  await page.getByRole("link", { name: "فایل‌ها" }).click();
  await expect(page.getByText(/۳۳.*۰*٪ از ۳ سؤال/)).toBeVisible();
});

test("a password-protected PDF explains what to do", async ({ page }) => {
  await page.goto("/#documents");
  await page.getByLabel("فایل").setInputFiles("../tests/fixtures/encrypted.pdf");
  await page.getByLabel("نام دسته").fill("رمزدار");
  await page.getByRole("button", { name: "اضافه کردن فایل" }).click();
  await expect(page.getByRole("alert")).toContainText("رمز دارد");
});

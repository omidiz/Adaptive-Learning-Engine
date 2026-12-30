import { expect, test, type Page } from "@playwright/test";

const CSV = [
  "سؤال,پاسخ",
  "نورون چیست؟,سلول عصبی که پیام را منتقل می‌کند",
  "What does the axon do?,It carries signals away from the cell body",
  "سؤال بدون پاسخ,",
].join("\n");

async function importCsv(page: Page, deck: string, csv: string) {
  await page.goto("/#library");
  await page.getByLabel("فایل").setInputFiles({
    name: "cards.csv",
    mimeType: "text/csv",
    buffer: Buffer.from(csv),
  });
  await page.getByLabel("نام دسته").fill(deck);
  await page.getByLabel("حوزه").selectOption("science");
  await page.getByRole("button", { name: "وارد کردن" }).click();
}

test("import a file, review it, and see it on the progress page", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByRole("heading", { name: "هنوز کارتی ندارید" })).toBeVisible();

  await importCsv(page, "علوم اعصاب", CSV);
  await expect(page.getByText("۲ کارت به «علوم اعصاب» اضافه شد.")).toBeVisible();
  await page.getByText("۱ ردیف وارد نشد").click();
  await expect(page.getByText("خط ۴: پاسخ ندارد")).toBeVisible();

  await page.getByRole("link", { name: "شروع مرور" }).click();
  await expect(page.getByText("نورون چیست؟")).toBeVisible();
  await expect(page.getByText("سلول عصبی")).toBeHidden();

  // By mouse.
  await page.getByRole("button", { name: "نشان دادن پاسخ" }).click();
  await expect(page.getByText("سلول عصبی")).toBeVisible();
  await page.getByRole("button", { name: "آسان" }).click();
  await expect(page.getByText(/کارت قبلی .* روز دیگر برمی‌گردد/)).toBeVisible();

  // By keyboard, with a Persian digit.
  await expect(page.getByText("What does the axon do?")).toBeVisible();
  await page.locator("body").press("Space");
  await expect(page.getByText("It carries signals")).toBeVisible();
  await page.evaluate(() => dispatchEvent(new KeyboardEvent("keydown", { key: "۱" })));
  await expect(page.getByText(/کارت قبلی .* دقیقه دیگر برمی‌گردد/)).toBeVisible();
  await expect(page.getByText("امروز ۲ مرور انجام دادید.")).toBeVisible();

  await page.getByRole("link", { name: "پیشرفت" }).click();
  await expect(page.getByText("در کل ۲ مرور ثبت شده است")).toBeVisible();
  await expect(page.getByText("۰ مرور از ۵۰ مرور لازم")).toBeVisible();
});

test("an answer whose response was lost is counted once after retrying", async ({ page }) => {
  await importCsv(page, "شبکه", "پایتخت ایران؟,تهران");
  await page.getByRole("link", { name: "شروع مرور" }).click();
  await page.getByRole("button", { name: "نشان دادن پاسخ" }).click();

  // The server stores the answer, but the browser never hears back.
  await page.route("**/api/review/*", async (route) => {
    await route.fetch();
    await route.abort();
  });
  await page.getByRole("button", { name: "آسان" }).click();
  await expect(page.getByRole("alert")).toContainText("به سرور وصل نشد");
  await page.unroute("**/api/review/*");

  const before = await (await page.request.get("/api/progress")).json();
  await page.getByRole("button", { name: "دوباره بفرست" }).click();
  await expect(page.getByText(/کارت قبلی .* روز دیگر برمی‌گردد/)).toBeVisible();
  const after = await (await page.request.get("/api/progress")).json();
  expect(after.reviews).toBe(before.reviews);
});

test("a file that cannot be read explains what to do", async ({ page }) => {
  await importCsv(page, "خراب", "PK\u0003\u0004");
  await expect(page.getByRole("alert")).toContainText("Notes in Plain Text");
  await expect(page.getByRole("link", { name: "خراب" })).toHaveCount(0);
});

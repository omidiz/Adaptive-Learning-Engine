<div dir="rtl">

# Adaptive Learning Engine

سیستمی که یاد می‌گیرد شما چگونه یاد می‌گیرید: برای هر کارت، حافظه‌ی شما را مدل می‌کند، زمان مرور بعدی را از آن به دست می‌آورد و دقت پیش‌بینی خودش را به شما نشان می‌دهد.

**وضعیت:** فاز ۰ و ۱ از [نقشه‌ی راه](docs/roadmap.md). مرور روزانه، ورود CSV و Anki، دو زمان‌بند (FSRS و SM-2) و صفحه‌ی پیشرفت آماده است. استخراج مفهوم از PDF، مدل دانش و بنچمارک‌ها هنوز ساخته نشده‌اند.

## اجرا

به Docker نیاز دارید:

</div>

```bash
docker compose up --build
```

<div dir="rtl">

سپس <http://localhost:8000> را باز کنید و از بخش «کارت‌ها» فایل [`examples/sample.csv`](examples/sample.csv) یا فایل خودتان را وارد کنید.

- **CSV:** کدگذاری UTF-8، ستون اول سؤال و ستون دوم پاسخ. سطر عنوان اختیاری است.
- **Anki:** از File › Export گزینه‌ی Notes in Plain Text را انتخاب کنید. کارت‌های جای‌خالی (cloze) پشتیبانی می‌شوند؛ سؤال‌های تصویری رد می‌شوند.

این نسخه حساب کاربری ندارد و فقط از همین رایانه در دسترس است. آن را روی اینترنت قرار ندهید.

### تنظیمات

| متغیر | پیش‌فرض | کار |
|---|---|---|
| `ALE_NEW_ITEMS_PER_DAY` | `20` | بیشترین کارت تازه در روز |
| `ALE_EXPERIMENT_ENABLED` | `true` | تقسیم تصادفی کارت‌های تازه بین FSRS و SM-2. با `false` همه FSRS می‌شوند |

### پشتیبان‌گیری

تاریخچه‌ی مرور قابل بازسازی نیست؛ مرتب از آن نسخه بگیرید:

</div>

```bash
docker compose exec -T db pg_dump -U ale ale > backup.sql
```

<div dir="rtl">

## طراحی

- **گزارش مرور فقط افزودنی است.** هر پاسخ همراه با پیش‌بینی سیستم، نسخه‌ی زمان‌بند و سیاست انتخاب ذخیره می‌شود. وضعیت حافظه از روی آن مشتق می‌شود و با `python -m ale.rebuild` دوباره ساخته می‌شود.
- **آزمایش کور است.** رابط پیش از نمره‌دهی و پس از آن نشان نمی‌دهد کارت با کدام روش زمان‌بندی می‌شود، چون روی نمره‌ی کاربر اثر می‌گذارد.
- **سنجش صادقانه.** FSRS در روز مرور قبلی احتمال ۱ می‌دهد، پس فقط مرورهای با فاصله‌ی دست‌کم یک روز در سنجش دقت می‌آیند. SM-2 احتمال تولید نمی‌کند و برایش عددی ساخته نمی‌شود.

</div>

```
backend/ale/engine/    memory schedulers: pure, no database or clock
backend/ale/content/   file importers
backend/ale/services/  import, review queue, progress
backend/ale/db/        schema and migrations
backend/ale/api/       FastAPI routes
frontend/              React app and end-to-end tests
```

<div dir="rtl">

## توسعه

به [uv](https://docs.astral.sh/uv/)، Node 22 و PostgreSQL نیاز دارید.

</div>

```bash
docker compose up -d db
docker compose exec db createdb -U ale ale_test
uv run alembic upgrade head
uv run uvicorn ale.api.app:app --reload
```

```bash
cd frontend && npm install && npm run dev
```

<div dir="rtl">

تست‌ها پایگاه‌داده‌ی `ale_test` را خالی می‌کنند و به `ale` دست نمی‌زنند:

</div>

```bash
uv run pytest
```

```bash
cd frontend && npm run build && npm run e2e
```

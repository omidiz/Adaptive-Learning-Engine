<div dir="rtl">

# Adaptive Learning Engine

سیستمی که یاد می‌گیرد شما چگونه یاد می‌گیرید: از کتاب و جزوه‌ی شما سؤال می‌سازد، برای هر کارت حافظه‌ی شما را مدل می‌کند، زمان مرور بعدی را از آن به دست می‌آورد و دقت پیش‌بینی خودش را به شما نشان می‌دهد.

**وضعیت:** فاز ۰ تا ۲ از [نقشه‌ی راه](docs/roadmap.md). ساختن سؤال از فایل، مرور روزانه، ورود CSV و Anki، دو زمان‌بند (FSRS و SM-2) و صفحه‌ی پیشرفت آماده است. کیفیت سؤال‌ها هنوز سنجیده نشده و هر چهار حوزه «آزمایشی» هستند. مدل دانش و بنچمارک‌ها هنوز ساخته نشده‌اند.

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

### ساختن سؤال از فایل

از بخش «فایل‌ها» یک PDF، Word، PowerPoint یا فایل متنی اضافه کنید و بازه‌ی صفحه را انتخاب کنید. دو راه هست:

- **دستی، بدون کلید:** برنامه متن درخواست و PDF همان صفحه‌ها را می‌دهد. آن‌ها را به claude.ai یا چت دیگری ببرید و پاسخ JSON را در برنامه بگذارید.
- **خودکار، با کلید API:** کلید [Anthropic](https://platform.claude.com/) را در فایل `.env` کنار `docker-compose.yml` بگذارید: `ANTHROPIC_API_KEY=...`. صفحه‌ها به Anthropic فرستاده می‌شوند و مدل پیش‌فرض نگهداری ۳۰روزه‌ی داده لازم دارد. برآورد هزینه پیش از ساخت در دسترس است.

هر سؤال نقل‌قول و شماره‌ی صفحه دارد. برنامه وجود نقل‌قول را در صفحه بررسی می‌کند و سؤال بی‌منبع را رد می‌کند. **این بررسی درستی پاسخ را ثابت نمی‌کند**؛ برای همین هیچ سؤالی بدون تأیید شما وارد مرور نمی‌شود. متن صفحه‌ی اسکن‌شده قابل بررسی خودکار نیست و سؤال‌هایش فقط تک‌تک و کنار تصویر صفحه تأیید می‌شوند.

این نسخه حساب کاربری ندارد و فقط از همین رایانه در دسترس است. آن را روی اینترنت قرار ندهید.

### تنظیمات

| متغیر | پیش‌فرض | کار |
|---|---|---|
| `ALE_NEW_ITEMS_PER_DAY` | `20` | بیشترین کارت تازه در روز |
| `ANTHROPIC_API_KEY` | خالی | ساختن خودکار سؤال. اختیاری |
| `ALE_GENERATION_MODEL` | `claude-opus-5-6` | مدل سازنده‌ی سؤال |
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
- **آزمون ۳۰روزه.** هر کارت آزمایش یک بار، ۳۰ تا ۳۷ روز پس از اولین مرور، جداگانه پرسیده می‌شود تا FSRS و SM-2 با معیاری یکسان مقایسه شوند.
- **پاسخ تایپی اجرا نمی‌شود.** عبارت ریاضی با فهرستی بسته از عمل‌ها خوانده و در چند نقطه مقایسه می‌شود. نتیجه فقط نمره‌ی پیشنهادی است.
- **آزمایش کور است.** رابط پیش از نمره‌دهی و پس از آن نشان نمی‌دهد کارت با کدام روش زمان‌بندی می‌شود، چون روی نمره‌ی کاربر اثر می‌گذارد.
- **سنجش صادقانه.** FSRS در روز مرور قبلی احتمال ۱ می‌دهد، پس فقط مرورهای با فاصله‌ی دست‌کم یک روز در سنجش دقت می‌آیند. SM-2 احتمال تولید نمی‌کند و برایش عددی ساخته نمی‌شود.

</div>

```
backend/ale/engine/    memory schedulers, answer checking: pure, no database or clock
backend/ale/content/   file readers, question requests, quote verification, LLM client
backend/ale/services/  import, documents, generation, approval, review queue, progress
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

تست‌ها پایگاه‌داده‌ی `ale_test` (و با `-n auto` برای هر پردازه یک `ale_test_gw…`) را خالی می‌کنند و به `ale` دست نمی‌زنند:

</div>

```bash
uv run pytest -n auto
```

```bash
cd frontend && npm run build && npm run e2e
```

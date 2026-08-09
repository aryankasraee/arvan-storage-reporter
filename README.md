# arvan-usage-report

گزارش روزانه‌ی ترافیک و حجم باکت‌های ابر آروان (Object Storage API v1.0.0).
فقط پایتون ۳ و کتابخانه‌ی استاندارد — چیزی نصب نمی‌خواد.

## راه‌اندازی

```bash
export ARVAN_API_KEY="Apikey xxxxxxxxxxxxxxxx"
# یا: echo "Apikey xxxx" > ~/.arvan-api-key
```

اگه کلید بدون پیشوند بدی، خودش `Apikey ` رو جلوش می‌ذاره.

## استفاده

```bash
python3 arvan_report.py                       # ۷ روز کامل اخیر (تا دیروز)
python3 arvan_report.py --week                # هفته‌ی کامل قبل، شنبه تا جمعه
python3 arvan_report.py --days 30
python3 arvan_report.py --from 1405-05-10 --to 1405-05-16   # جلالی
python3 arvan_report.py --from 2026-08-01 --to 2026-08-07   # میلادی
python3 arvan_report.py --bucket media-prod --bucket backups
python3 arvan_report.py --html report.html --csv report.csv --quiet
python3 arvan_report.py --json - | jq '.buckets[].totals'
```

سال کمتر از ۱۷۰۰ رو جلالی حساب می‌کنه، بقیه رو میلادی.

اگه `--html` یا `--csv` یا `--json` رو **بدون مقدار** بدی، خودش اسم می‌سازه:
`arvan-report_<شروع>_<پایان>.<پسوند>`. با `--outdir` هم می‌گی کجا بیفتن.

### فلگ‌های مهم

| فلگ | کار |
|---|---|
| `--days N` | N روز کامل اخیر (پیش‌فرض ۷) |
| `--week` | شنبه تا جمعه‌ی هفته‌ی گذشته |
| `--from` / `--to` | بازه‌ی دلخواه، هر دو با هم |
| `--bucket NAME` | فقط این باکت، قابل تکرار |
| `--calendar jalali\|gregorian\|both` | تقویم تاریخ‌ها (پیش‌فرض both) |
| `--unit GB` | همه‌ی اعداد با یک واحد ثابت |
| `--json` / `--csv` / `--html` | خروجی فایل، یا `-` برای stdout |
| `--outdir DIR` | مسیرهای نسبی خروجی توی این پوشه بیفتن |
| `--quiet` | گزارش متنی رو چاپ نکن |
| `--no-metrics` / `--no-operations` | درخواست‌های اضافه رو نزن (سریع‌تر) |
| `--workers N` | تعداد باکت هم‌زمان (پیش‌فرض ۶) |

## Docker

```bash
cp .env.example .env      # کلید رو داخلش بذار
docker compose build
docker compose run --rm report
```

پوشه‌ی `./storage` روی هاست به `/app/storage` داخل کانتینر mount می‌شه و
همه‌ی خروجی‌ها همون‌جا می‌ریزن (`ARVAN_REPORT_OUTDIR` توی image ست شده).

آرگومان اضافه بدی، جای `REPORT_ARGS` توی `.env` رو می‌گیره:

```bash
docker compose run --rm report --days 30 --html --calendar jalali
docker compose run --rm report --bucket media-prod --json -   # روی stdout
```

### اجرای دوره‌ای

```bash
docker compose --profile scheduler up -d
docker compose --profile scheduler logs -f scheduler
```

هر `SCHEDULER_INTERVAL_SECONDS` ثانیه (پیش‌فرض 86400 یعنی روزی یک بار) گزارش
می‌گیره و توی `storage` می‌ریزه. اگه یه بار خطا بخوره، لاگ می‌کنه و دور بعد
دوباره تلاش می‌کنه — کانتینر نمی‌افته.

### متغیرهای `.env`

| متغیر | کار |
|---|---|
| `ARVAN_API_KEY` | کلید API |
| `REPORT_ARGS` | فلگ‌های پیش‌فرض وقتی آرگومان ندی |
| `SCHEDULER_INTERVAL_SECONDS` | فاصله‌ی اجرای سرویس scheduler |
| `TZ` | «دیروز» و «هفته‌ی گذشته» از روی همین حساب می‌شن |
| `APP_UID` / `APP_GID` | صاحب فایل‌های `storage` روی هاست |
| `ARVAN_BASE_URL` | آدرس API |

روی لینوکس حتماً `APP_UID`/`APP_GID` رو با `id -u` و `id -g` خودت پر کن،
وگرنه فایل‌های `storage` مال کاربر دیگه‌ای می‌شن.

نکته: `env_file` توی compose بر متغیر شل اولویت داره. یعنی
`SOMEVAR=x docker compose up` چیزی رو که توی `.env` هست عوض نمی‌کنه —
`.env` رو ویرایش کن یا برای اجرای تکی از `docker compose run -e VAR=x` استفاده کن.

## چی گزارش می‌ده

برای هر باکت، به تفکیک روز با اسم روز فارسی:

- **آپلود** — `uploadBytes`
- **bypass** و **cached** — دو جزء ترافیک دانلود
- **جمع ترافیک** — هر سه با هم
- **استوریج** — `storageBytes` همون روز، به‌علاوه‌ی اوج بازه

و کنارش وضعیت فعلی هر باکت (تعداد آبجکت، حجم، multipart، شمارش
درخواست‌ها به تفکیک نوع) و عملیات‌های بازه (موفق از کل). آخر گزارش هم
خلاصه‌ی کل حساب: حجم کل، تعداد آبجکت، تعداد باکت از سقف، و ترافیک بازه.

## نکته‌ی مهم درباره‌ی فیلتر تاریخ

spec فقط نوشته `reportDate` از عملگرهای gte و lte پشتیبانی می‌کنه، ولی
syntax دقیقش رو ننوشته. پس دو کار می‌کنیم:

1. پیش‌فرض `reportDate[gte]=...&reportDate[lte]=...` فرستاده می‌شه.
   با `--date-filter-style filter|colon|none` می‌تونی عوضش کنی.
2. **جواب همیشه سمت کلاینت دوباره فیلتر می‌شه.** اگه سرور پارامتر رو
   نادیده بگیره، گزارش باز هم فقط بازه‌ی خواسته‌شده رو نشون می‌ده.

روزهایی که API هیچ رکوردی براشون برنگردونه صفر حساب می‌شن و با `*`
(یا ردیف کم‌رنگ در HTML) علامت می‌خورن — تا با «مصرف صفر» قاطی نشن.

## تست

```bash
python3 -m unittest discover -s tests -t .
```

۵۷ تست، بدون شبکه. تبدیل تقویم جلالی با مقادیر مرجع تست شده
(نوروز ۱۳۹۹ تا ۱۴۰۵، سال کبیسه‌ی ۱۴۰۳) و کل بازه‌ی ۲۰۱۸ تا ۲۰۲۸ round-trip می‌شه.

## ساختار

```
arvan_report.py     CLI
arvan/api.py        کلاینت HTTP، retry و نگاشت خطا
arvan/dates.py      تبدیل جلالی/میلادی، اسم روز، ساخت بازه
arvan/report.py     جمع‌آوری و شکل‌دهی داده
arvan/render.py     خروجی متن / JSON / CSV / HTML
Dockerfile
docker-compose.yml  سرویس report (یک‌بار) و scheduler (دوره‌ای)
docker/entrypoint.sh
```

# arvan-usage-report

گزارش مصرف ابر آروان. فقط پایتون ۳ و کتابخانه‌ی استاندارد — چیزی نصب نمی‌خواد.

دو تا ابزار، چون دو تا منبع داده هست:

| ابزار | چی می‌ده | با چی |
|---|---|---|
| `arvan_report.py` | ترافیک و حجم **روزانه‌ی کل حساب** | `apiKey` |
| `arvan_buckets.py` | مصرف **به تفکیک باکت** | `panelToken` |

جدا بودنشون دلیل داره: API عمومی گزارش به تفکیک باکت نمی‌ده. پارامتر `bucket`
رو روی `/v1/reports/*` نادیده می‌گیره و همیشه عدد کل حساب رو برمی‌گردونه.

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
| `--calendar jalali\|gregorian\|both` | تقویم تاریخ‌ها (پیش‌فرض both) |
| `--unit GB` | همه‌ی اعداد با یک واحد ثابت |
| `--json` / `--csv` / `--html` | خروجی فایل، یا `-` برای stdout |
| `--outdir DIR` | مسیرهای نسبی خروجی توی این پوشه بیفتن |
| `--quiet` | گزارش متنی رو چاپ نکن |
| `--account ALIAS` | فقط این حساب، قابل تکرار |
| `--tag NAME` | برچسب دستی روی اسم فایل |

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
docker compose run --rm report --account technical --json -   # روی stdout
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

## گزارش به تفکیک باکت (arvan_buckets.py)

API عمومی هیچ گزارشی به تفکیک باکت نمی‌ده — پارامتر `bucket` رو روی
`/v1/reports/*` نادیده می‌گیره و همیشه عدد کل حساب رو برمی‌گردونه. این با تست
ثابت شده: پاسخ برای `bucket=A` و `bucket=B` و حتی یک باکت ناموجود بایت‌به‌بایت
یکسانه. `/v1/buckets/{name}/metrics` هم `404` می‌ده.

پس عدد هر باکت از API پنل میاد:

```
GET https://api.arvanstorage.ir/panel/v1/dashboard/general/buckets/
```

یک درخواست، همه‌ی باکت‌ها، هرکدوم با `storage_bytes` و
`download_traffic_bytes` و `upload_traffic_bytes` و `total_objects`.

```bash
export ARVAN_PANEL_TOKEN="Bearer xxxx"     # از DevTools روی panel.arvancloud.ir
python3 arvan_buckets.py --outdir ./storage --html --csv --json
python3 arvan_buckets.py --list
python3 arvan_buckets.py --diff storage/snapshots/A.json storage/snapshots/B.json
```

### شمارنده‌ها ماه شمسی‌ان

`download_traffic_bytes` یعنی **از اول ماه شمسی تا حالا**، نه مادام‌العمر و نه
پنجره‌ی متحرک. این رو اندازه گرفتم: جمع این فیلد روی همه‌ی باکت‌ها دقیقاً برابر
شد با ترافیک دانلود کل حساب از ۱ مرداد ۱۴۰۵ (۲۰۲۶-۰۷-۲۳) تا امروز —
1351.49 GB در برابر 1351.49 GB.

دو تا نتیجه داره:

1. یک اجرا = مصرف از اول ماه تا الان.
2. مصرف یک بازه‌ی کوتاه‌تر = تفاضل دو snapshot.

برای همین هر اجرا یه snapshot توی `storage/snapshots/` می‌ذاره و اگه snapshot
قبلی‌ای باشه، مصرف بین اون دو تا رو هم چاپ می‌کنه. امروز یه بار بزن، فردا یه بار
دیگه — اجرای دوم بهت می‌گه هر باکت توی اون یک روز چقدر مصرف کرده.

سر ماه شمسی شمارنده صفر می‌شه. کد کاهش عدد رو ریست تشخیص می‌ده (نه مصرف منفی) و
تو گزارش علامت می‌زنه.

### با Docker

```bash
docker compose run --rm buckets              # یک بار
docker compose --profile daily up -d         # هر روز، تاریخچه خودش ساخته می‌شه
```

## چند حساب (accounts.json)

هر حساب یه alias کوتاه داره و یه `label` اختیاری برای اسم نمایشی:

```json
{
  "accounts": [
    {
      "alias": "classeh",
      "label": "کلاسه — حساب اصلی",
      "apiKey": "Apikey xxxx",
      "panelToken": "Bearer xxxx"
    },
    { "alias": "backup-acct", "label": "حساب بکاپ", "apiKey": "Apikey yyyy" }
  ]
}
```

نمونه‌ش توی `accounts.example.json` هست. خودِ `accounts.json` تو gitignore هست.

```bash
python3 arvan_buckets.py                       # همه‌ی حساب‌ها
python3 arvan_buckets.py --account classeh     # فقط یکی، قابل تکرار
python3 arvan_buckets.py --list-accounts
python3 arvan_report.py --account classeh --account backup-acct --week
```

### همون چیز، توی .env

اگه فایل جدا نمی‌خوای، برای هر حساب یه دسته متغیر بذار. alias همون چیزیه که
بین `ARVAN_ACCOUNT_` و پسوند میاد — کوچک می‌شه و `_` به `-` تبدیل می‌شه:

```
ARVAN_ACCOUNT_CLASSEH_PANEL_TOKEN=Bearer xxxx
ARVAN_ACCOUNT_CLASSEH_API_KEY=Apikey xxxx
ARVAN_ACCOUNT_CLASSEH_LABEL=کلاسه — حساب اصلی

ARVAN_ACCOUNT_DOVOM_PANEL_TOKEN=Bearer yyyy
ARVAN_ACCOUNT_DOVOM_LABEL=حساب دوم
```

پسوندهای مجاز: `_API_KEY` `_PANEL_TOKEN` `_LABEL` `_BASE_URL` `_PANEL_URL`.

یا همون JSON تک‌خطی، که تو `.env` هم جا می‌شه:

```
ARVAN_ACCOUNTS=[{"alias":"classeh","panelToken":"Bearer xxxx"},{"alias":"dovom","panelToken":"Bearer yyyy"}]
```

ترتیب خوندن: `--accounts FILE`، بعد `ARVAN_ACCOUNTS_FILE`، بعد `ARVAN_ACCOUNTS`،
بعد `./accounts.json` و `~/.arvan-accounts.json`، بعد متغیرهای
`ARVAN_ACCOUNT_<ALIAS>_*`، و آخرش تک‌حسابیِ `ARVAN_API_KEY`.

حسابی که کلید لازمِ اون گزارش رو نداشته باشه رد می‌شه و اسمش گفته می‌شه —
مثلاً حسابی که فقط `apiKey` داره تو گزارش باکت‌ها (که `panelToken` می‌خواد)
نمیاد.

## خط زمانی

هر باکت یه ردیف، هر بازه‌ی بین دو snapshot یه ستون. برای هر حساب جدا،
با **همه‌ی بازه‌هایی که تا حالا ثبت شده**.

هر اجرای عادی خودش می‌سازدش — لازم نیست کاری بکنی:

```bash
python3 arvan_buckets.py --outdir ./storage --html --csv --json
```

اگه فقط تایم‌لاین رو می‌خوای، بدون شبکه و بدون گرفتن snapshot جدید:

```bash
python3 arvan_buckets.py --timeline --outdir ./storage --html --csv
```

با `--no-timeline` هم می‌شه تو اجرای عادی نسازدش.

```
باکت                    15:58     16:14     16:42       19:25         جمع
narcis-academy-ir       -         -         269.70 MB   1,751.18 MB   2,020.88 MB
tasnimsch-ir            -         -         741.82 MB   1,017.00 MB   1,758.83 MB
soolaha-sch-ir          -         -         440.24 MB   262.90 MB     703.14 MB
جمع ستون                0.00 MB   0.00 MB   3,817.36 MB 5,457.08 MB   9,274.43 MB
```

`-` یعنی اون باکت تو اون بازه مصرفی نداشته. ردیف‌ها بر حسب جمع کل مرتب می‌شن.
اگه بازه‌ها چند روز رو بگیرن، ستون‌ها تاریخ هم می‌گیرن.

حداقل دو تا snapshot لازمه، وگرنه بازه‌ای وجود نداره و همینو می‌گه.

### `--top` فقط ترمینال را کوتاه می‌کند

فایل‌ها همیشه کاملن — HTML و CSV و JSON همه‌ی باکت‌ها رو دارن، هر عددی که به
`--top` بدی. `--top` فقط جدولی که تو ترمینال چاپ می‌شه رو کوتاه می‌کنه تا
اسکرول نکنی.

## چند بار در روز

اسم فایل‌ها تا دقیقه دقت داره، پس اجراهای مکرر روی هم نمی‌افتن:

```
buckets_classeh_2026-08-09_0900.html
buckets_classeh_2026-08-09_1400.html
buckets_classeh_2026-08-09_1558_before-deploy.html
```

`--tag` برچسب دستی می‌ذاره. snapshotها هم جدا نگه داشته می‌شن:
`storage/snapshots/<alias>/<تاریخ>T<ساعت>.json`. هر اجرا با نزدیک‌ترین snapshot
قبلی مقایسه می‌شه، پس اگه ساعتی بگیری مصرف ساعتی درمیاد و اگه روزی یک بار،
مصرف روزانه.

ساعتی با داکر:

```bash
SCHEDULER_INTERVAL_SECONDS=3600 docker compose --profile daily up -d
```

حواست باشه: عددهای پنل از تجمیع سمت آروان میان و لحظه‌ای نیستن. فاصله‌ی خیلی
کوتاه (چند دقیقه) ممکنه صفر نشون بده چون هنوز عدد جدیدی ثبت نشده.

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

spec نوشته `reportDate` از gte و lte پشتیبانی می‌کنه ولی syntax رو ننوشته.
تست کردم: فقط `reportDate=gte:X&reportDate=lte:Y` کار می‌کنه. شکل براکتی
(`reportDate[gte]=`) و `filter[reportDate][gte]=` نادیده گرفته می‌شن و کل
تاریخچه رو برمی‌گردونن، و `reportDate=gte:X,lte:Y` صفحه‌ی خطای HTML می‌ده.

چون هیچ‌کدوم از این‌ها تو spec نیست، **خروجی همیشه سمت کلاینت هم فیلتر می‌شه.**
اگه فردا رفتار سرور عوض شد، گزارش باز هم فقط بازه‌ی خواسته‌شده رو نشون می‌ده.

روزهایی که API رکوردی برنگردونه صفر حساب می‌شن و با `*` (یا ردیف کم‌رنگ در
HTML) علامت می‌خورن — تا با «مصرف صفر» قاطی نشن.

## تست

```bash
python3 -m unittest discover -s tests -t .
```

۱۳۰ تست، بدون شبکه. تبدیل تقویم جلالی با مقادیر مرجع تست شده
(نوروز ۱۳۹۹ تا ۱۴۰۵، سال کبیسه‌ی ۱۴۰۳) و کل بازه‌ی ۲۰۱۸ تا ۲۰۲۸ round-trip می‌شه.

## ساختار

```
arvan_report.py     CLI
arvan/api.py        کلاینت HTTP، retry و نگاشت خطا
arvan/dates.py      تبدیل جلالی/میلادی، اسم روز، ساخت بازه
arvan/report.py     جمع‌آوری و شکل‌دهی داده
arvan/render.py     خروجی متن / JSON / CSV / HTML
arvan_buckets.py    CLI گزارش به تفکیک باکت (API پنل)
arvan/panel.py      کلاینت پنل، snapshot و تفاضل
arvan/panel_render.py خروجی گزارش باکت‌ها
arvan/accounts.py   چند حساب با alias
Dockerfile
docker-compose.yml  سرویس report (یک‌بار) و scheduler (دوره‌ای)
docker/entrypoint.sh
```

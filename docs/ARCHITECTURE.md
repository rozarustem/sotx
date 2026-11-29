# Sotx arxitekturasi — bir qarashda

**1)** AWS ga tayyorlik · **2)** bulut arxitekturasi va portlar · **3)** qaysi arxitektura tanlangan va nega · **4)** kod xaritasi (qaysi papka va fayl nima qiladi) · **5–7)** ishga tushirish, deploy, himoya uchun dalillar.

---

## 1. AWS ga tayyormi?

| Qism | Holat | Qayerda |
|---|---|---|
| Backend (Django + gunicorn) | ✅ tayyor | `config/`, `core/`, `sales/`, `inventory/`, `purchasing/`, `finance/`, `debts/` |
| Frontend (HTML shablonlar + CSS + JS) | ✅ tayyor, backend bilan bitta konteynerda | `templates/`, `static/` |
| Ma'lumotlar bazasi | ✅ PostgreSQL. Lokalda — kompyuteringizda, AWS da — **RDS** | `config/settings.py` → `DATABASES` |
| Fayllar (rasmlar, Excel) | ✅ lokalda `media/`, AWS da — **S3** (`USE_S3=1`) | `config/settings.py` → `STORAGES` |
| Docker image | ✅ `Dockerfile` (statik fayllar ichida, WhiteNoise bilan) | `Dockerfile` |
| Infratuzilma kod sifatida | ✅ Terraform: default VPC, ALB, ASG, RDS, S3, IAM, SG, CloudWatch, ECR | `infra/` |
| CI/CD | ✅ GitHub Actions: lint → test → build → ECR → rolling deploy | `.github/workflows/ci-cd.yml` |
| Testlar | ✅ 177 ta test (PostgreSQL da) | `*/tests*.py` |
| Sirlar | ✅ kodda yo'q: AWS da SSM Parameter Store, lokalda `.env` (gitga kirmaydi) | `infra/main.tf`, `.gitignore` |

**Siz qilishingiz kerak bo'lganlar** (bularni o'zingiz qilasiz, chunki ular sizning AWS akkauntingiz va pulingiz bilan bog'liq):
1. AWS akkaunt, AWS CLI va Terraform o'rnatish.
2. Loyihani GitHub ga yuklash (CI/CD faqat GitHub da ishlaydi).
3. `terraform apply` — bu **pullik** resurslarni yaratadi (taxminan ALB + RDS + 2×EC2).
4. Platforma egasi akkauntini AWS dagi bazada yaratish. Lokal `admin/admin` u yerga **o'tmaydi**.

Batafsil qadamlar — [6-bo'lim](#6-deploy-qadamlari).

---

## 2. Bulut arxitekturasi

```
                            Foydalanuvchi (brauzer)
                                    │ HTTP 80 / HTTPS 443
                       ┌────────────▼─────────────┐
                       │ Application Load Balancer│  SG "alb": 80/443 ← internet
                       │  tekshiruv: GET /health/ │  (DB ga SELECT 1 qiladi)
                       └──────┬────────────┬──────┘
                    8000 (faqat ALB dan)   │
              ┌───────────────▼──┐   ┌─────▼────────────┐
              │ EC2  (AZ-a)      │   │ EC2  (AZ-b)      │  ← Auto Scaling Group
              │ Docker konteyner │   │ Docker konteyner │     min 2, max 4 (hozir: 2→3)
              │ Django+gunicorn  │   │ Django+gunicorn  │     CPU 50% / 100 so'rov
              │ + HTML/CSS/JS    │   │ + HTML/CSS/JS    │  SG "app": 8000 ← ALB
              └───┬─────────┬────┘   └────┬────────┬────┘
                  │  5432   └──────┬──────┘        │ S3 API (IAM rol, kalitsiz)
                  │         ┌──────▼───────┐  ┌────▼────────────┐
                  │         │ RDS          │  │ Amazon S3       │ mahsulot rasmlari,
                  │         │ PostgreSQL 17│  │ (yopiq bucket)  │ Excel hisobotlar
                  │         │ SG "db":     │  └─────────────────┘
                  │         │ 5432 ← app   │
                  │         └──────────────┘
                  └── loglar ──► CloudWatch Logs   ·   metrikalar + alarmlar ──► CloudWatch

 Sirlar (DB paroli, SECRET_KEY) ──► SSM Parameter Store ──► EC2 ishga tushganda o'qiydi

 GitHub ──push main──► Actions: ruff → testlar → docker build → ECR → instance refresh
                       (AWS ga OIDC rol bilan kiradi — GitHub da access key YO'Q)
```

### Har bir xizmat nima uchun kerak

| Xizmat | Vazifasi |
|---|---|
| **EC2** | Ilova konteyneri ishlaydigan serverlar (Amazon Linux 2023 + Docker). |
| **Application Load Balancer** | So'rovlarni sog'lom serverlar orasida taqsimlaydi. `/health/` javob bermagan serverga trafik yubormaydi. Foydalanuvchi uchun yagona manzil. |
| **Auto Scaling Group** | Yuk oshsa server qo'shadi, kamaysa olib tashlaydi, buzilgan serverni almashtiradi. min 2 — ikki Availability Zone, max 4 — xarajat chegarasi. Hozirgi deploy: min 2, max 3 — akkauntdagi 8 vCPU limiti: penaura 2, Sotx 4 (yuk oshsa 6). |
| **Launch Template + user-data** | Yangi server o'zi sozlanadi: Docker, ECR dan image, SSM dan sirlar (`infra/user_data.sh.tftpl`). |
| **ECR** | Docker image ombori (CI shu yerga yuklaydi). |
| **RDS PostgreSQL** | Boshqariladigan baza: zaxira nusxa, shifrlash. Internetdan ko'rinmaydi (`publicly_accessible=false`). |
| **S3** | Mahsulot rasmlari va Excel hisobotlar. Bucket yopiq, kirish IAM rol orqali. |
| **Security Groups** | Zanjir: internet → ALB(80/443) → app(8000) → DB(5432). Har qatlam faqat oldingisidan qabul qiladi. SSH yopiq, shell uchun SSM Session Manager. |
| **IAM** | EC2 roli: faqat shu bucket, `/possystem/*` parametrlari, ECR pull, log yozish. GitHub roli: faqat ECR push va instance refresh, faqat `main` branch. |
| **SSM Parameter Store** | DB paroli va `SECRET_KEY` (SecureString). Kodda ham, GitHub da ham yo'q. |
| **CloudWatch** | Konteyner loglari (`/possystem/app`), EC2/ALB/RDS metrikalari, alarmlar (UnHealthyHostCount, RDS CPU). |

### Ochiq portlar va ularning vazifasi (PDF 2.4)

| Port | Kimga ochiq | Nima uchun |
|---|---|---|
| **80 (HTTP)** | internet → ALB | sayt manzili; HTTPS ulangach 443 ga yo'naltiradi |
| **443 (HTTPS)** | internet → ALB | shifrlangan ulanish (domen + ACM sertifikat bo'lsa) |
| **8000** | faqat ALB → EC2 | ilova (gunicorn). Internetdan to'g'ridan-to'g'ri ochiq emas |
| **5432 (PostgreSQL)** | faqat EC2 → RDS | baza. Internetga umuman ochiq emas (`publicly_accessible=false`) |
| **22 (SSH)** | **yopiq** | serverga kirish SSM Session Manager orqali (kalitsiz, portsiz). Kerak bo'lsa faqat `ssh_cidr` dagi bitta IP uchun ochiladi |

### Nega bir nechta server bir vaqtda ishlay oladi ("stateless")
- **Sessiyalar bazada** (`SESSION_ENGINE=db`) — foydalanuvchi istalgan serverga tushsa ham tizimdan chiqib ketmaydi.
- **Fayllar S3 da**, server diskida emas.
- **Sozlamalar faqat environment orqali** (12-factor): bitta image lokalda, CI da va AWS da ishlaydi.
- **Migratsiya qulf bilan** (`migrate_safe` — PostgreSQL advisory lock): bir vaqtda 4 ta server ishga tushsa ham bitta marta bajariladi.
- **Pul va qoldiq** `transaction.atomic` + `select_for_update` bilan o'zgaradi: ikki serverdagi ikki kassir bitta oxirgi mahsulotni ikki marta sota olmaydi, kassa manfiyga tushmaydi.
- **Jonli yangilanish** (`static/js/live.js`) sahifani har 15 soniyada serverdan qayta so'raydi. Ma'lumot bazadan olinadi, shuning uchun qaysi serverga tushishidan qat'i nazar bir xil natija chiqadi.

---

## 3. Qaysi arxitektura tanlangan va nega

Bitta nom bilan: **qatlamli modulli monolit** (Layered Modular Monolith), **Client-Server** modelida, Django'ning
**MVC (MVT)** andozasi bilan, **DDD** g'oyalari asosida modullarga bo'lingan; bulutda **3-tier** bo'lib joylashgan.

| Arxitektura turi | Ishlatildimi | Loyihada qanday |
|---|---|---|
| **Client-Server** | ✅ | Brauzer (mijoz) → Django server. Kassir, do'kon egasi, platforma egasi — hammasi brauzerdan |
| **Qatlamli (Layered / N-Tier)** | ✅ asosiy | Kodda: Taqdimot (shablon, JS) → View → **Service / Selector** → Model. Bulutda: ALB → EC2 → RDS va S3 (3-tier) |
| **MVC** | ✅ (Django MVT) | Model = `models.py`, Controller = `views/`, View = `templates/` |
| **Monolit (modulli)** | ✅ | Bitta ilova, bitta Docker image, bitta deploy; ichida 6 ta alohida modul |
| **DDD** | ✅ yengil shakli | Har modul — bitta biznes sohasi (bounded context): Savdo, Ombor, Xarid, Moliya, Qarzlar. Nomlar biznes tilida (`Account` = kassa, `StockLot` = partiya) |
| Mikroservislar | ❌ | 1-sabab |
| Hodisalarga asoslangan (Event-Driven) | ❌ | 4-sabab |
| Serversiz (Serverless) | ❌ | 5-sabab |
| MVVM | ◐ faqat JS vidjetlarida | Butun ilova MVVM emas (6-sabab). Lekin POS oyna (`pos.js`) va etiketka konstruktori (`labels.js`) shu g'oyada: holat (`cart`, `design`) → `render()` ekranni qayta chizadi; DOM'dan ma'lumot o'qilmaydi |
| TDD (testlar orqali ishlab chiqish) | ✅ usul sifatida | Bu arxitektura emas, ish usuli. Har biznes qoidasi (`services.py`, `selectors.py`) uchun unit test bor; pul qoidasi `split_payment` bazasiz sof funksiya sifatida testlanadi. CI testlar o'tmasa deploy qilmaydi |

**Nega aynan shu:**
1. **Monolit, mikroservis emas.** Bitta savdo bir vaqtda uchta narsani o'zgartiradi: ombor qoldig'ini, kassadagi
   pulni va chek raqamini. Monolitda bu bitta `transaction.atomic` — yoki hammasi saqlanadi, yoki hech biri.
   Mikroservislarda bu uch xil baza va "Saga" kerak bo'lardi: qimmat, sekin va xatoga moyil. Loyiha hajmi
   mikroservisni oqlamaydi. Modullar aniq ajratilgani uchun keyin kerak bo'lsa ajratish oson.
2. **Qatlamli + Service qatlami.** Biznes qoidalari (pul manfiyga tushmaydi, qoldiq yetmasa sotilmaydi) faqat
   `services.py` da. POS sahifasi, Excel import va API bitta funksiyani chaqiradi: qoida takrorlanmaydi,
   testlar shu qatlamni tekshiradi.
3. **DDD g'oyalari, lekin to'liq DDD emas.** Modullar biznes sohalari bo'yicha bo'lingan va bir-biriga faqat
   servis / selector funksiyalari orqali murojaat qiladi. Repository, aggregate klasslari kabi og'ir qismlar
   qo'shilmadi: Django ORM bu ishni o'zi bajaradi, ular faqat murakkablik qo'shardi.
4. **Event-driven emas.** Do'konda "darhol va aniq" muhim: sotuv tugashi bilan qoldiq va kassa to'g'ri bo'lishi
   kerak. Navbat (queue) orqali kechikib yangilash xatoga olib keladi. Jonli yangilanish uchun oddiy so'rov
   (`live.js`, 15 soniya) yetarli.
5. **Serverless emas.** POS ish kuni davomida to'xtovsiz ishlaydi; Lambda'da "sovuq start" va baza ulanishlari
   muammo bo'ladi. EC2 + Auto Scaling barqaror va PDF talabiga (EC2) mos.
6. **Server tomonida render (SSR), alohida SPA emas.** Bitta image, bitta deploy; JS faqat kerakli joyda
   (POS oyna). Frontend va backend bitta qatlamli tizimda qoladi.

---

## 4. Kod xaritasi — qaysi papka va fayl nima qiladi

### Har modulda bir xil tartib

Qaysi modulni ochmang, fayl nomi uning vazifasini aytadi:

| Fayl | Qatlam | Qoidasi |
|---|---|---|
| `urls.py` | Marshrut | manzil → view funksiyasi |
| `views/` | **HTTP qatlami** (yupqa) | so'rovni o'qiydi, servis / selector chaqiradi, sahifa qaytaradi. Biznes qoidasi yo'q. Har ekran guruhi alohida faylda |
| `forms.py` | Kiritish | foydalanuvchi kiritgan ma'lumotni tekshirish |
| `services.py` | **Biznes qoidalari (yozish)** | pul, qoldiq, raqamlash faqat shu yerda o'zgaradi (`transaction.atomic` + `select_for_update`) |
| `selectors.py` | **O'qish (hisob-kitob)** | hisobot, kassa qoldig'i, ogohlantirishlar — faqat o'qiydi, hech narsani o'zgartirmaydi |
| `models.py` | Ma'lumot | jadvallar; har jadvalda `organization` — do'konlar bir-birini ko'rmaydi |
| `tests*.py` | Tekshiruv | `tests_services.py` / `tests_selectors.py` — servislar uchun unit testlar, `tests.py` — sahifa va ruxsat testlari (jami 177) |

Qoida: **view → service (yozish) yoki selector (o'qish) → model**. Modullar bir-birining jadvaliga to'g'ridan-to'g'ri
yozmaydi, faqat servis orqali (masalan, `sales` → `inventory.services.change_stock()`).

### Papkalar

```
possystem/
├── config/                 ⚙  settings.py (hamma qiymat environment'dan), urls.py (modullarni ulaydi)
│
├── core/                   🧱 POYDEVOR: do'kon, filial, xodim, ruxsat, platforma
│   ├── models.py              Organization, Branch, User (+ruxsatlar), PlatformSettings, DefaultItem
│   ├── services.py            do'kon / filial yaratish, standartlarni qo'llash
│   ├── middleware.py          har so'rovda: til, do'kon, filial (request.org, request.branch)
│   ├── permissions.py         @module_required, @reports_required
│   ├── views/
│   │   ├── system.py          /health/ (load balancer tekshiruvi), til va filial almashtirish
│   │   ├── dashboard.py       bosh sahifa
│   │   ├── staff.py           xodimlar
│   │   ├── shop_settings.py   tashkilot, filiallar, kassalar, qaytarish sabablari
│   │   └── platform.py        platforma egasi paneli
│   ├── urls.py
│   └── crud.py · excel.py · i18n.py · barcodes.py   umumiy vositalar: ro'yxat/forma, Excel, UZ/RU/EN lug'at,
│                                      shtrix-kod chizish (EAN-13, Code 128) va ichki kodlar
│
├── sales/                  🛒 SAVDO
│   ├── services.py            create_sale(), create_return(), pay_debt() (chek bo'yicha yoki eng eskisidan)
│   ├── selectors.py           hisobot: foyda, top mahsulotlar, xodimlar; Excel varaqlari
│   └── views/                 pos.py (POS oyna + API) · history.py (savdolar, chek) · customers.py · reports.py
│
├── inventory/              📦 OMBOR
│   ├── services.py            change_stock() (FEFO partiyalar), ko'chirish, inventarizatsiya
│   ├── selectors.py           kam qolgan va muddati yaqin mahsulotlar, etiketka namunasi
│   ├── excel_io.py            mahsulot / inventarizatsiya Excel'ini o'qish
│   ├── labels.py              etiketka maydonlari, tayyor shablonlar, dizaynni tekshirish
│   └── views/                 products.py · stock.py · transfers.py · counts.py · excel.py · labels.py
│
├── purchasing/             🚚 XARID: services.py (qabul qilish, faktura bo'yicha to'lash), selectors.py (ochiq fakturalar)
│
├── finance/                💰 MOLIYA — PULNING YAGONA MANBAI
│   ├── models.py              Account (kassa), Transaction (har yozuvning sababi: category), Loan (olingan/berilgan qarz)
│   ├── services.py            record() — kassa balansini o'zgartiradigan YAGONA joy; kirim/chiqim; ko'chirish; qarz olish/qaytarish
│   ├── selectors.py           kassa qoldig'i, davr bo'yicha kirdi/chiqdi (Bosh sahifa, Hisobot, Moliya shundan oladi)
│   └── forms.py · views.py    Kirim / Chiqim oynasi: sabab tanlanadi (ijara, ish haqi, qarzni yopish...)
│
├── debts/                  🧾 QARZLAR — hamma ochiq qarz bitta joyda (sales, purchasing, finance'ning USTIDA)
│   ├── selectors.py           open_debts(): mijoz cheklari, yetkazib beruvchi fakturalari, qarzlar; odam bo'yicha guruhlash
│   ├── services.py            settle(): tanlangan chek / faktura / qarzni o'z moduli orqali yopadi
│   └── views.py               Hisobotlar → Qarzlar sahifasi (+ Excel), Kirim/Chiqim oynasi uchun ro'yxat (JSON)
│
├── templates/  static/     🖥  FRONTEND: HTML (modul nomli papkalar), app.css, pos.js, live.js, ui.js
├── infra/                  ☁  AWS: Terraform (main.tf, variables.tf, outputs.tf, user_data)
├── .github/workflows/      🔁 CI/CD
├── Dockerfile · docker-compose.yml   📦 image va kompyuterda ishlatish
└── docs/                   📖 shu hujjat
```

### Modullar orasidagi bog'liqlik (faqat yuqoridan pastga)

```
debts  ──►  sales, purchasing  ──►  finance, inventory  ──►  core
```
Quyi modul yuqoridagini hech qachon import qilmaydi: `finance` (pul daftari) `sales` yoki `purchasing` ni bilmaydi,
ular `finance.services.record()` ni chaqiradi. Bir nechta modulni birlashtiradigan ish (qarzlar ro'yxati) alohida
`debts/` modulida, hammasining ustida turadi. View va formalar (taqdimot qatlami) istalgan modul servisini chaqira oladi.

### So'rov yo'li (misol: POS oynada sotish)

```
Brauzer: static/js/pos.js ──POST /pos/api/checkout/──► sales/urls.py
   ──► core/middleware.py        kim? qaysi do'kon, filial, til?
   ──► core/permissions.py       POS oynaga ruxsati bormi?
   ──► sales/views/pos.py        api_checkout(): JSON'ni o'qiydi, servisni chaqiradi
   ──► sales/services.py         create_sale()  ┐ bitta tranzaksiya:
          ├─ inventory/services.py  change_stock()  — qoldiq kamayadi (muddati yaqin partiya birinchi)
          ├─ finance/services.py    record()        — faol kassaga pul tushadi
          └─ chek raqami (do'kon bo'yicha ketma-ket) ┘ biror qadam xato bo'lsa — hammasi bekor
   ──► PostgreSQL (kompyuterda Docker, AWS'da RDS)
   ◄── JSON: chek raqami → pos.js chekni ko'rsatadi
```

### Ma'lumot qayerda saqlanadi

| Nima | Lokal | AWS |
|---|---|---|
| Do'konlar, xodimlar, mahsulotlar, savdolar, pul... | Docker: PostgreSQL 17 (`possystem-db-1`), baza `posplatform`, volume `possystem_pgdata` | RDS PostgreSQL, baza `possystem` |
| Mahsulot rasmlari, Excel eksportlar | `media/` papka | S3 bucket (`products/`, `exports/`) |
| CSS / JS | `static/` | Docker image ichida (WhiteNoise) |
| Sirlar | `.env` | SSM Parameter Store |
| Loglar | `docker compose logs app` | CloudWatch Logs `/possystem/app` |

---

## 5. Kompyuterda ishlatish (Docker)

Kundalik ish AWS'dagi bilan bir xil Docker image'da ishlaydi: alohida Docker project **`possystem`**
(boshqa loyihalarga, masalan penaura'ga, aralashmaydi):

| Konteyner | Vazifasi | AWS'dagi o'rni |
|---|---|---|
| `possystem-app-1` | Django + gunicorn, http://localhost:8001, admin `/admin/` | EC2 dagi konteyner |
| `possystem-db-1` | PostgreSQL 17, ma'lumot `possystem_pgdata` volume'ida, `localhost:5434` | RDS |
| `./media` papka | mahsulot rasmlari, Excel eksportlar | S3 |

```powershell
docker compose up -d --build
```
Yoki ish stolidagi **Sotx** yorlig'i (`scripts/start-sotx.ps1`).

---

## 6. Deploy qadamlari

**0. Kerakli dasturlar:** [AWS CLI](https://aws.amazon.com/cli/), [Terraform](https://developer.hashicorp.com/terraform/install), Docker Desktop, Git.

**1. AWS ga kirish** (kalitlarni hech qayerga commit qilmang):
```powershell
aws configure
```

**2. Kodni GitHub ga yuklash** (`.env`, `media/`, `backups/`, `demo_credentials.txt` `.gitignore` tufayli yuklanmaydi):
```powershell
git init; git add .; git commit -m "Sotx POS platforma"; git branch -M main
git remote add origin https://github.com/<login>/<repo>.git; git push -u origin main
```

**3. Avval faqat image ombori (ECR)** — serverlar ishga tushganda image allaqachon tayyor bo'lishi uchun:
```powershell
cd infra; terraform init
terraform apply -target="aws_ecr_repository.app" -var="github_repo=<login>/<repo>"
```

**4. Birinchi image'ni yuklash** — `terraform output ecr_url` dagi manzilga (loyiha papkasida):
```powershell
aws ecr get-login-password --region eu-central-1 | docker login --username AWS --password-stdin <ecr_url_domeni>
docker build -t <ecr_url>:latest .; docker push <ecr_url>:latest
```

**5. Qolgan hamma narsa** (ALB, EC2 + Auto Scaling, RDS, S3, IAM, CloudWatch) — **pullik resurslar!**
```powershell
cd infra; terraform apply -var="github_repo=<login>/<repo>"
```
Serverlar 3–5 daqiqada ko'tariladi; `terraform output app_url` → `/health/` → `{"status": "ok"}`.

**6. GitHub → Settings → Variables:** `AWS_REGION`, `AWS_ROLE_ARN`, `ECR_REPOSITORY`, `ASG_NAME` (qiymatlar `terraform output` da). Shundan keyin har `main` ga push avtomatik deploy qiladi.
Akkauntda vCPU limiti tor bo'lsa (Free plan: 8 vCPU) yana `MIN_HEALTHY_PERCENT = 0`: deploy paytida eski server avval almashtiriladi (3–5 daqiqa uzilish), chunki qo'shimcha server uchun joy yo'q.

**7. Platforma egasi akkaunti:** AWS Console → EC2 → instansiya → **Connect → Session Manager**:
```bash
sudo docker exec -it pos python manage.py createsuperuser
```
Kuchli parol qo'ying (lokal `admin/admin` faqat sinov uchun edi). So'ng `terraform output app_url` manzilida kiring → **Platforma paneli** → do'konlar yarating.

**8. Domen va HTTPS:** domen DNS'i Route 53 da bo'lsa, `infra/*.auto.tfvars` ga ikki qator yetarli:
```hcl
domain       = "sotx.penaura.uz"
route53_zone = "penaura.uz"
```
Terraform bepul ACM sertifikat oladi, uni Route 53 orqali tasdiqlaydi, `sotx` yozuvini load balancer'ga yo'naltiradi, 443 ni ochadi va 80 ni https'ga yo'naltiradi. Zonadagi boshqa yozuvlarga tegilmaydi.
DNS boshqa joyda bo'lsa: ACM sertifikatini qo'lda olib, `-var="certificate_arn=..."` bering.

**Hozirgi deploy:** https://sotx.penaura.uz — Sydney (ap-southeast-2), 2 × t3.micro (2 zona, yuk oshsa 3), RDS db.t4g.micro.

### Real ma'lumot: noldan boshlash yoki lokal bazani ko'chirish
- **Tavsiya: noldan boshlash.** AWS dagi baza bo'sh boshlanadi. Unda faqat migratsiyalar yaratgan platforma standartlari (o'lchov birliklari, sabablar va h.k.) bo'ladi. Lokal bazangizda test savdolari bor, ularni real tizimga olib o'tmagan ma'qul.
- **Lokal ma'lumotni ko'chirish kerak bo'lsa:** `pg_dump -Fc posplatform > pos.dump` → faylni S3 ga yuklang → Session Manager orqali instansiyada `pg_restore --no-owner -d <RDS manzili> pos.dump`. Mahsulot rasmlarini `media/products/` dan S3 bucket dagi `products/` ga nusxalang.

### Xarajat va tozalash
ALB, RDS (db.t4g.micro), t3.micro server(lar) — pullik. Himoyadan keyin: `terraform destroy` (hammasi o'chadi, ma'lumot ham).
Xarajatni kamaytirish kerak bo'lsa (PDF 7-band): `terraform apply -var="asg_min=1"` — bitta server bilan ishlaydi,
yuk oshsa Auto Scaling baribir qo'shadi. Ikki server (standart) — bitta Availability Zone ishdan chiqsa ham sayt ishlashi uchun.

---

## 7. Himoya uchun dalillar (PDF talablari)
- **Public manzil:** `terraform output app_url`
- **DB ulanishi:** `<manzil>/health/` → `{"status": "ok"}` (bazaga `SELECT 1`)
- **S3:** Hisobotlar → "Excel yuklab olish" → bucket dagi `exports/`; mahsulot rasmi → `products/`
- **Security Group / IAM:** AWS Console yoki `infra/main.tf`
- **Monitoring:** CloudWatch → Log groups `/possystem/app`, metrikalar, alarmlar
- **Auto scaling:** ASG → Activity tab; yuk berish: `hey -z 2m -c 50 http://<alb>/health/`
- **CI/CD:** GitHub → Actions tab (lint → test → deploy)
- **Clean code:** `ruff check .` (CI darvozasi), servis qatlami, yupqa view'lar, 177 ta test; murakkablik chegarasi (`ruff --select C901`) ≤ 10

# Sotx — POS platforma (SaaS) · Django + PostgreSQL + AWS

Ko'p do'konli savdo platformasi. Ochiq ro'yxatdan o'tish yo'q: platforma egasi do'konga akkaunt sotganda
**Platforma paneli** (`/platform/`) orqali do'kon va egasi uchun login-parol yaratadi, muddatni belgilaydi.
Do'konlar bir-birining ma'lumotini ko'rmaydi (har jadvalda `organization`). Interfeys 3 tilda (UZ / RU / EN).
Loyiha turi: **TPS / ERP** (Bulutli texnologiyalar fani).

> 📖 **Arxitektura bir qarashda** — AWS tayyorligi, bulut sxemasi, qaysi papka nima qiladi, deploy qadamlari:
> [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)

## Papkalar

| Papka | Nima |
|---|---|
| `config/` | Sozlamalar (hammasi environment dan) va barcha URL lar |
| `core/` | Poydevor: do'kon, filial, xodim, ruxsatlar, platforma paneli, Excel, tarjimalar |
| `inventory/` | Ombor: mahsulotlar, qoldiq, partiyalar, ko'chirish, inventarizatsiya |
| `purchasing/` | Xarid: yetkazib beruvchilar, xarid hujjatlari |
| `sales/` | POS oyna, cheklar, qaytarish, mijozlar, qarzlar, hisobotlar |
| `finance/` | Kassalar balansi, tranzaksiyalar (sababi bilan), olingan / berilgan qarzlar |
| `debts/` | Barcha ochiq qarzlar bitta joyda: Hisobotlar → Qarzlar, Kirim/Chiqim'da qarzni yopish |
| `templates/`, `static/` | Frontend: HTML, CSS, JS |
| `infra/` | AWS infratuzilmasi (Terraform) |
| `.github/workflows/` | CI/CD |

Har modulda bir xil tartib: `urls.py` → `views/` (HTTP, yupqa) → `services.py` (yozish: biznes qoidalari)
yoki `selectors.py` (o'qish: hisob-kitob) → `models.py`. Arxitektura turi va nega tanlangani:
[docs/ARCHITECTURE.md, 3-bo'lim](docs/ARCHITECTURE.md#3-qaysi-arxitektura-tanlangan-va-nega).

## Modullar (chap menyu)

| Bo'lim | Imkoniyatlar |
|---|---|
| Bosh sahifa | Davr bo'yicha savdo, to'lov turlari, qarzlar, 7 kunlik grafik, kassalar — jonli yangilanadi |
| Kassa | Kartochkali katalog, shtrix-kod, savat; Naqd / Terminal / Pul o'tkazish / Qarz (faqat tanlangan mijozga); qaytarish shu yerning o'zida (sabab → chek → mahsulot → pul qaytarish usuli). Qoldig'i 0 bo'lgan mahsulot sotilmaydi |
| Xarid | Yetkazib beruvchilar, xarid hujjati → omborga kirim, qisman to'lov, qarz |
| Ombor | Qoldiqlar, ichki va filiallararo ko'chirish, inventarizatsiya (Excel), omborlar, ko'chirish sabablari |
| Mahsulotlar | Qo'shish / tahrirlash / Excel import-eksport (qoldiq 0 bilan kiradi — faqat Xarid yoki Inventarizatsiya orqali oshadi), kategoriya, o'lchov birligi, 🔴/🟢 holat, muddat; **etiketkalar**: o'z dizayningiz (konstruktor), chop etish, ichki shtrix-kod (200… EAN-13) |
| Moliya | Kassalar (mas'ul xodim bilan), to'lov turlari bo'yicha balans, tranzaksiyalar. Kirim / Chiqim sabab bilan (ijara, ish haqi, qarz...); qarzni yopishda ochiq qarzlar ro'yxatidan tanlanadi, summa o'zi yoziladi. Kassa manfiyga tushmaydi |
| Mijozlar | Qarzlar, to'lov qabul qilish, manzil, Excel |
| Xodimlar | Lavozim, modul bo'yicha ruxsatlar, filialga bog'lash |
| Hisobotlar | Davr, filial, xodim filtrlari; Excel (S3 ga ham saqlanadi). Kassir faqat o'z savdolarini ko'radi. **Qarzlar**: bizga qarzdorlar / bizning qarzimiz, odam bo'yicha, hujjat va mahsulotlari bilan |
| Sozlamalar | Tashkilot, filiallar (yangi filialga ombor va kassa avtomatik), qaytarish sabablari |

**Platforma paneli** (`/platform/`, faqat siz): do'kon yaratish, tahrirlash, +30 / +365 kun, bloklash, yangi parol berish,
**Standart sozlamalar** — yangi do'konlarga beriladigan o'lchov birliklari, sabablar, kategoriyalar, sinov muddati,
dollar kursi, filial/ombor/kassa nomlari (bazada saqlanadi, paneldan tahrirlanadi).

## Ishga tushirish (Docker: Django + PostgreSQL)

Kundalik ish Docker'da: alohida `possystem` project, 2 ta konteyner — `possystem-app-1` (Django + gunicorn)
va `possystem-db-1` (PostgreSQL 17). Ma'lumotlar `possystem_pgdata` volume'ida, rasmlar loyihadagi `media/` papkada.

**Eng oson:** ish stolidagi **Sotx** yorlig'i (`scripts/start-sotx.ps1`) — Docker Desktop'ni yoqadi, konteynerlarni
ko'taradi va http://localhost:8001 ni ochadi.

```powershell
docker compose up -d --build     # yoqish (birinchi marta yoki kod o'zgargandan keyin --build)
docker compose down              # to'xtatish (ma'lumot volume'da saqlanadi)
docker compose logs -f app       # server loglari
docker compose exec app python manage.py createsuperuser   # yangi platforma egasi
```
- Sayt: http://localhost:8001 · Django admin: http://localhost:8001/admin/
- Bazaga pgAdmin / psql bilan ulanish: `localhost:5434`, baza `posplatform` (parol `.env` da)
- Zaxira nusxa: `docker compose exec db pg_dump -U postgres -Fc posplatform > backups\sotx.dump`

Dasturchi rejimi (Docker'siz, kod o'zgarishi darhol ko'rinadi; Windows'dagi PostgreSQL bilan):
```powershell
python -m venv venv
.\venv\Scripts\pip install -r requirements.txt
copy .env.example .env        # DB_PASSWORD, SECRET_KEY
.\venv\Scripts\python manage.py migrate
.\venv\Scripts\python manage.py runserver 8002
```

## Sifat

```powershell
.\venv\Scripts\ruff check .
.\venv\Scripts\python manage.py test
```
177 ta test: servislar uchun unit testlar (pul, qoldiq, raqamlash, litsenziya, etiketka), ruxsatlar, do'konlar izolyatsiyasi, Excel, har sahifa ochilishi,
tarjimalar to'liqligi. CI har push da shularni PostgreSQL da ishga tushiradi.

## Bulut talablari

| Talab | Yechim |
|---|---|
| Deploy (EC2, public manzil) | EC2 (Auto Scaling) + Application Load Balancer |
| Managed DB | Amazon RDS PostgreSQL (private) |
| Object Storage | Amazon S3: mahsulot rasmlari, Excel hisobotlar |
| Xavfsizlik | Security Groups, IAM (minimal huquq), SSM Parameter Store, IMDSv2 |
| Monitoring | CloudWatch Logs, metrikalar, alarmlar |
| Load balancing | ALB, `/health/` tekshiruvi |
| Auto scaling | ASG (standart 2→4; hozirgi deploy 2→3), CPU 50% va 100 so'rov/instansiya |
| CI/CD | GitHub Actions: lint → test → build → ECR → rolling instance refresh (OIDC, kalitsiz) |
| Clean code | ruff (CI darvozasi), servis qatlami, yupqa view'lar, testlar |

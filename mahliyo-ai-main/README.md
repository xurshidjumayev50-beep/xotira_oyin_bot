# 🌙 Mahliyo AI — Aqlli O'zbek Sun'iy Intellekti

<p align="center">
  <img src="static/images/logo.svg" width="90" alt="Mahliyo AI Logo" />
</p>

<p align="center">
  <b>Mahliyo</b> — Gemini va ChatGPT kabi ilg'or imkoniyatlarga ega, o'zbek tilida tabiiy va ravon muloqot qiluvchi zamonaviy sun'iy intellekt platformasi.
</p>

<p align="center">
  <img src="https://img.shields.io/badge/Python-3.12-blue.svg" alt="Python 3.12" />
  <img src="https://img.shields.io/badge/Flask-3.1-success.svg" alt="Flask" />
  <img src="https://img.shields.io/badge/Docker-Ready-2496ED.svg" alt="Docker" />
  <img src="https://img.shields.io/badge/Design-Midnight%20Blue-12153e.svg" alt="Theme" />
  <img src="https://img.shields.io/badge/O'zbek-Tili-3ccbb7.svg" alt="Uzbek" />
</p>

---

## ✨ Asosiy Xususiyatlari

- 🌌 **Premium Ko'k Midnight Dizayn:** Haqiqiy milliy naqshlar (geometric Islamic pattern) bilan bezatilgan shinam va zamonaviy ko'k UI interfeysi.
- ⚡ **Tezkor va Ravon Muloqot:** Google Gemini 3.5 Flash integratsiyasi; foydalanuvchi yozgan tilda javob beradi.
- 💬 **So'zma-so'z javoblar:** Oddiy chat OpenRouter SSE oqimi orqali matnni darhol ko'rsatadi; model ishlamasa Gemini server kalitidan foydalaniladi.
- 🔑 **Server AI kalitlari:** API kalitlari faqat muhit o'zgaruvchilaridan olinadi va brauzerga yuborilmaydi. Fayl yaratish va rasm tahlili uchun Gemini kaliti talab qilinadi.
- 📝 **Dasturlash Yordami:** Python, JavaScript, TypeScript, Java, C/C++, C#, Go, Rust, PHP, Ruby, Swift, Kotlin, SQL, HTML va CSS kodlarini yozish hamda tahlil qilish.
- 🗣️ **Ovozli O'qish (Text-to-Speech):** Mahliyo bergan javoblarni ovoz chiqarib o'qitish imkoniyati.
- 📷 **Rasm tahlili:** JPEG, PNG yoki WebP rasmini yuborib savol bering.
- 📝 **Markdown va Kodlar Sintaksisi:** Kodlarni chiroyli ranglar bilan ajratib ko'rsatish va bir tugma bilan nusxa olish.
- 💾 **Suhbatlar Tarixi (Persistent History):** Barcha yozishmalar saqlanib qoladi va istalgan vaqtda qayta ochilishi mumkin.
- 🐳 **Docker & Docker Compose:** 1 ta buyruq bilan konteynerda ishga tushirishga to'liq tayyor.
- 💾 **Doimiy ma'lumotlar:** Suhbatlar Docker volume'da saqlanadi; yaratilgan fayllar 30 daqiqa davomida vaqtinchalik saqlanadi.
- 📄 **Haqiqiy o'quv fayllari:** AI tuzilgan JSON qaytaradi; Python undan Word, PPTX va formulali Excel fayllarini yaratadi.
- 🛡️ **Admin va so'rov cheklovi:** `/admin` faqat `ADMIN_PASSWORD` bilan ochiladi; chat daqiqasiga 15, fayl yaratish soatiga 10 so'rov bilan cheklangan.

---

## 🚀 Loyihani Ishga Tushirish

### 1-Usul: Docker orqali (Tavsiya etiladi)

Loyiha papkasida quyidagi buyruqni bering:

```bash
# Docker konteynerni qurish va fonda ishga tushirish
docker compose up -d --build
```

Yoki oddiy Docker buyrug'i orqali:

```bash
docker build -t mahliyo-ai .
docker run -d -p 5000:5000 --name mahliyo-ai-container mahliyo-ai
```

Brauzerda oching: **`http://localhost:5000`**

---

### 2-Usul: Python orqali (Mahalliy)

1. **Virtual muhitni faollashtiring:**
```bash
python3 -m venv venv
source venv/bin/activate
```

2. **Kutubxonalarni o'rnating:**
```bash
pip install -r requirements.txt
```

3. **Serverni yoqing:**
```bash
python app.py
```
Yoki Gunicorn orqali:
```bash
gunicorn --bind 0.0.0.0:5000 --workers 1 --threads 4 --timeout 240 app:app
```

Serverni birinchi marta ishga tushirishdan oldin `.env` faylida `SECRET_KEY` uchun tasodifiy, maxfiy qiymat belgilang. Uni yaratish uchun:
```bash
python3 -c "import secrets; print(secrets.token_hex(32))"
```

### 3-Usul: Render yoki Google Cloud Run orqali ommaga chiqarish

Render Web Service uchun start command: `gunicorn --bind 0.0.0.0:$PORT --workers 1 --threads 4 --timeout 240 app:app`. `Procfile` va Dockerfile ham shu timeout bilan sozlangan. Render Environment’da `SECRET_KEY`, `ADMIN_PASSWORD`, `OPENROUTER_API_KEY`, `GEMINI_API_KEY` va kerak bo'lsa `OPENROUTER_MODEL` belgilang. `/health` endpointi monitoring uchun oddiy `ok` qaytaradi.

Flask-Limiter standart holatda bir workerli server uchun xotira omboridan foydalanadi. Bir nechta instance/worker ishlatilsa, umumiy Redis manzilini `RATELIMIT_STORAGE_URI` sifatida belgilang.

### Google Cloud Run

Loyiha allaqachon Cloud Run uchun tayyor: `PORT` muhit o'zgaruvchisi qo'llab-quvvatlanadi, Dockerfile va `/api/health` endpoint mavjud. Quyidagi komanda bilan bir bosqichda deploy qilinadi:

```bash
cp .env.example .env
# .env ichida SECRET_KEY, OPENROUTER_API_KEY va GEMINI_API_KEY ni to'ldiring
export PROJECT_ID=your-google-cloud-project-id
export REGION=us-central1
export SERVICE_NAME=mahliyo-ai
bash deploy-cloudrun.sh
```

Agar `gcloud` o'rnatilmagan bo'lsa:
```bash
# macOS/Linux
curl https://sdk.cloud.google.com | bash
source ~/.bashrc
```

Keyin domen ulash uchun:
```bash
gcloud run services list
# Cloud Run > "Edit and deploy new revision" > "Custom domains" > "Add mapping"
```

Domenni ulashdan so'ng HTTPS avtomatik tizim tomonidan yaratiladi. `OPENROUTER_API_KEY` va `GEMINI_API_KEY` kod bazasiga yozilmasligi kerak; ularni Cloud Run environment variables yoki Google Secret Manager orqali saqlang.

Oddiy matnli suhbatlar `POST /api/chat/stream` orqali OpenRouter SSE oqimida keladi; OpenRouter ishlamasa, server Gemini'ga qaytadi. Fayl so'rovlari `POST /api/generate/artifact` oqimidan progress oladi. Tayyor fayllar `/download/<id>` orqali olinadi va 30 daqiqada avtomatik o'chiriladi.

Yozish maydoni yonidagi **🌐 Internet** tugmasi Google Search grounding'ni yoqadi yoki o'chiradi; tanlov brauzer xotirasida saqlanadi. Yoqilganda oddiy chat javoblari manbalarni ko'rsatadi. Rasm tahlili va slayd/Word/Excel yaratish oqimlari internet qidiruvidan foydalanmaydi.

### Akkauntlar va mehmon rejimi

Sidebar pastidagi **Kirish** orqali email va parol bilan akkaunt yarating yoki tizimga kiring. Akkaunt suhbatlari SQLite bazasida foydalanuvchiga bog'lab saqlanadi; tizimga kirmagan foydalanuvchilar avvalgidek mehmon rejimida ishlaydi va suhbatlari brauzerning mahalliy xotirasida qoladi. Parollar Werkzeug orqali xeshlanadi, login urinishlari IP bo'yicha cheklanadi. Google orqali kirish keyingi bosqichda qo'shiladi.

`/api/auth/register`, `/api/auth/login`, `/api/auth/logout` va `/api/auth/me` autentifikatsiya endpointlari hisoblanadi. `/api/conversations` endpointlari faqat joriy akkaunt suhbatlariga yoki mehmon rejimida akkauntga biriktirilmagan eski suhbatlarga ruxsat beradi.

Sidebar'dagi **Tarjima** paneli matnni avtomatik aniqlash yoki O'zbek lotin, O'zbek kirill, Ingliz, Rus va Turk tillari orasida tarjima qiladi. `POST /api/translate` endpointi 5 000 belgidan uzun matnni bo'laklarga ajratadi; tarjima uchun serverdagi `GEMINI_API_KEY` ishlatiladi.

---

## 🔑 API Kalitlarini Sozlash

1. Oddiy matnli chat uchun [OpenRouter](https://openrouter.ai/keys) sahifasidan API kalit oling. `.env` faylida `OPENROUTER_API_KEY` qiymatini belgilang. Model `OPENROUTER_MODEL` orqali tanlanadi va faqat `:free` bilan tugaydigan model ishlatiladi.
2. Gemini kalitini [Google AI Studio](https://aistudio.google.com/app/apikey) sahifasidan oling. U OpenRouter fallback'i, rasm tahlili, qidiruv, tarjima va JSON asosida hujjat/jadval yaratish uchun ishlatiladi. Asosiy model band bo'lsa, `GEMINI_FALLBACK_MODEL` ishlatiladi; vaqtinchalik 429/5xx xatolarida qisqa qayta urinish ham bor.
3. Kalitlarni `.env` yoki deployment muhit o'zgaruvchilarida saqlang. `.env.example`da faqat bo'sh qiymatlar bor; `.env` Git'ga qo'shilmaydi. Admin panel `/admin` yo'lida, paroli esa `ADMIN_PASSWORD` muhit o'zgaruvchisida bo'ladi. Brauzerga kalit kiritish imkoniyati yo'q.
```env
OPENROUTER_API_KEY=
OPENROUTER_MODEL=meta-llama/llama-3.3-70b-instruct:free
GEMINI_API_KEY=AIzaSy...
GEMINI_MODEL=gemini-3.5-flash
GEMINI_FALLBACK_MODEL=gemini-2.5-flash
ADMIN_PASSWORD=
RATELIMIT_STORAGE_URI=memory://
PUBLIC_BASE_URL=https://mahliyo-ai-2.onrender.com
```

Kalitlarni o'zgartirgandan keyin Docker Compose'ni qayta ishga tushiring: `docker compose up -d`. Xavfsizlik uchun kodga kalit yozmang va terminal buyrug'i argumenti sifatida bermang.

Rasm yaratish qo'llab-quvvatlanmaydi; rasmni yuklab savol berish tahlil xizmati orqali ishlaydi. OpenRouter yoki Gemini kaliti avval ommaviy repozitoriyga kirgan bo'lsa, provider’da bekor qilib yangisini yarating.

---

## 📁 Loyiha Tuzilishi

```text
mahliyo-ai/
├── app.py                 # Flask server, API va JSON generatsiyasi
├── artifact_builder.py    # DOCX, PPTX va XLSX fayllarini Python'da yasash
├── Procfile               # Render/Gunicorn ishga tushirish buyrug'i
├── requirements.txt       # Python kutubxonalari
├── Dockerfile             # Docker konteyner fayli
├── docker-compose.yml     # Docker Compose konfiguratsiyasi
├── .dockerignore          # Docker istisnolari
├── .gitignore             # Git istisnolari
├── .env.example           # Muhit o'zgaruvchilari namunasi
├── static/
│   ├── css/
│   │   └── style.css      # Midnight ko'k va yalpiz rangli dizayn
│   ├── js/
│   │   └── app.js         # Chat, artifact progress va fayl ko'rish mantiqi
│   └── images/
│       ├── logo.svg       # Mahliyo yarim oy logotipi
│       └── pattern.svg    # Fon uchun geometrik naqsh
└── templates/
  ├── admin.html         # Admin paroli bilan himoyalangan boshqaruv
  └── index.html         # Asosiy veb sahifa
```

---

## 🌐 Muallif va Repozitoriy

- **Loyiha nomi:** Mahliyo AI
- **GitHub:** [https://github.com/xurshidjumayev50-beep](https://github.com/xurshidjumayev50-beep)
- **Versiya:** 1.4.0

# Kheyr Secure Messenger | پیام‌رسان امن خیر

**Version `2.0.0`** — See [RELEASE_NOTES_2.0.0.md](RELEASE_NOTES_2.0.0.md) | توضیحات انتشار در [RELEASE_NOTES_2.0.0.md](RELEASE_NOTES_2.0.0.md)

**A web-based, end-to-end encrypted messenger built with Django, WebRTC, and LiveKit.**  
**یک پیام‌رسان تحت وب با رمزنگاری سرتاسری (End-to-End)، ساخته‌شده با Django، WebRTC و LiveKit.**

---

## English

### Overview

**Kheyr** is a self-hosted, privacy-first messenger. Messages, file contents, filenames, and voice/video calls are encrypted end-to-end in the browser before transmission. Neither the Django admin nor a read-only database dump can read message content or real filenames.

### Features

- End-to-end encryption for text messages (NaCl Box: X25519 + XSalsa20-Poly1305 + AES-GCM 256)
- Encrypted file sharing (images, videos, audio, voice notes, documents) with **E2EE-encrypted filenames** sealed inside `meta_enc` (only generic placeholders like `file.enc` are sent to the server)
- Group and private voice/video calls with **self-hosted `livekit-client@2.5.7`** and frame-level E2EE:
  - Responsive fullscreen video grid with equal participant tiles and mirrored local PiP preview (native Fullscreen API + WebKit + CSS fallback)
  - Real-time incoming call alerts via `/ws/notify/` and **Web Push call notifications** with Join / Dismiss actions and auto-join deep links
  - Persisted `call_kind` (`audio` / `video`), automatic member key refresh before call creation, late-joiner track attachment, and proper session termination (`call_ended`)
- **TOFU Key Pinning & Safety Numbers:** Member public keys are pinned locally in IndexedDB; if a key changes on the server, sending messages, uploading files, voting, and starting calls are **blocked** until the user inspects the old vs. new SHA-256 fingerprint and explicitly approves the change
- Group chats, private chats, Saved Messages, replies, pins, reactions, polls, music player with client-side tag parsing, and image gallery lightbox
- Registration with username, primary password, and **per-user duress password**
- **Per-User Duress Password:** Wipes only the duress user's messages, uploaded files, profile photos, push subscriptions, room memberships, and cryptographic keys—leaving other users' data intact
- Admin approval for new accounts (without admin password-reset or public-key modification capability)
- Rate limiting on login, registration, and public-key updates
- Cryptographic proof-of-possession signature verification on public-key updates
- Automatic lock after inactivity, immediate clearing of raw passwords from `sessionStorage`, and session expiry on browser close
- Fail-closed **SHA-256 `CodeIntegrity` verification** covering 19 client JS and Service Worker files (including the self-hosted `livekit-client.umd.min.js`)
- Progressive Web App (PWA) with RTL Persian UI, dark/light themes, and customizable glassmorphism settings

### Cryptography & Security Hardening

| Layer | Mechanism |
|---|---|
| Primary / duress auth hash | PBKDF2-SHA256 (120,000 iterations, client-side) + Django password hasher server-side |
| Private-key derivation | PBKDF2-SHA256 (200,000 iterations) from password + per-user random salt + username |
| User key pair | NaCl Box (X25519), derived deterministically in browser; never sent to server |
| Public-key rotation | Requires proof-of-possession box over timestamped challenge |
| Key verification | Local TOFU pinning in `KeyDB` + SHA-256 Safety Numbers in Room Info & change-alert modal |
| Message / file / filename encryption | AES-GCM 256 with unique 96-bit IV; real filenames sealed inside E2EE `meta_enc` |
| AES key exchange | NaCl Box (X25519 + XSalsa20-Poly1305) per recipient |
| Voice / video calls | WebRTC (DTLS-SRTP) + self-hosted LiveKit Insertable Streams E2EE |
| Integrity verification | SHA-256 manifest verification across 19 JS/SW files (fail-closed) |

> **Important:** The user's private key is never stored on the server. The raw password is cleared from `sessionStorage` immediately after key derivation. If a user forgets their primary password, previous messages become permanently unreadable.

### Prerequisites

- Python 3.10+
- Git
- Optional: LiveKit server for voice/video calls

### Installation

#### 1. Clone the repository

```bash
git clone https://github.com/AmirSaeedGolbazi/Kheyr-secure-messenger
cd Kheyr-secure-messenger
```

#### 2. Create and activate a virtual environment

```bash
python -m venv venv
```

**Windows (PowerShell):**

```powershell
venv\Scripts\activate
```

**macOS / Linux:**

```bash
source venv/bin/activate
```

#### 3. Install dependencies

```bash
pip install django channels daphne django-pwa pillow cryptography
```

#### 4. Configure environment variables

Copy `kheyr_messenger/.env.example` to `kheyr_messenger/.env` and fill in your values:

```env
DJANGO_SECRET_KEY=replace-with-a-long-random-secret-key
DJANGO_DEBUG=False
DJANGO_ALLOWED_HOSTS=yourdomain.com,127.0.0.1,localhost
DJANGO_SECURE_SSL=True
DJANGO_CSRF_TRUSTED_ORIGINS=https://yourdomain.com

LIVEKIT_API_KEY=your-livekit-api-key
LIVEKIT_API_SECRET=replace-with-a-strong-livekit-secret
LIVEKIT_URL=wss://livekit.yourdomain.com
```

> Both `tweetnacl.min.js` and `livekit-client.umd.min.js` (v2.5.7) are already vendored under `kheyr_messenger/static/js/`—no external CDN is required.

#### 5. Run migrations, create an admin user, generate VAPID keys, and build integrity hashes

```bash
cd kheyr_messenger
python manage.py migrate
python manage.py createsuperuser
python manage.py set_app_password <admin_username>
python manage.py make_vapid_keys
python manage.py build_integrity
```

#### 6. (Optional) Start LiveKit for voice/video calls

Download `livekit-server` from the [LiveKit GitHub Releases page](https://github.com/livekit/livekit/releases) into `livekit/`:

```bash
cd livekit
./livekit-server --dev
```

### Running the Application

```bash
cd kheyr_messenger
python manage.py runserver 3233
```

Open [http://127.0.0.1:3233/](http://127.0.0.1:3233/) in your browser.

### Upgrading to 2.0.0

```bash
cd kheyr_messenger
python manage.py migrate
python manage.py build_integrity
```

After deploying, ask users to hard-refresh once so Service Worker `kheyr-v6` and the updated local scripts activate.

### Duress Password Behavior

1. Go to `/accounts/login/`.
2. Enter your **duress password** instead of your primary password.
3. **Scoped Wipe:** Only your own sent messages, uploaded encrypted files, profile photos, push subscriptions, room memberships, and cryptographic keys (`public_key`, `crypto_salt`) are wiped, and your key material is removed from other users' message key envelopes. Other users and their conversations remain unaffected.

### Security Model

#### Protected Threats

| Threat | Protection |
|---|---|
| Database / media inspection by admin or host | Only ciphertext, random IVs, generic file placeholders (`*.enc`), and public keys are stored; private keys never leave the browser. |
| Silent public-key substitution (MITM) | Local TOFU pinning detects key changes, blocks sending/calling, and requires explicit Safety Number confirmation. |
| Compromised third-party CDN | `livekit-client@2.5.7` and `tweetnacl` are self-hosted and included in `CodeIntegrity`. |
| Unauthorized public-key replacement | Updating `public_key` requires cryptographic proof-of-possession and is rate-limited. |
| Coerced device unlock (Duress) | Entering the duress password wipes only the coerced user's traces, keys, and envelopes. |
| Brute-force login / registration spam | IP + account rate limiting on login, registration, and key update endpoints. |
| Physical access after idle | Automatic key lock after inactivity and immediate erasure of raw passwords from `sessionStorage`. |
| Partial script tampering | Fail-closed SHA-256 `CodeIntegrity` verification across 19 JS/SW files on boot. |

#### Inherent Web Limitations

| Threat | Limitation |
|---|---|
| Malicious host with cPanel / SSH + DB write access | In a browser-served web app, an attacker who controls the server filesystem and DB can modify JS files and regenerate `CodeIntegrity` hashes together. Complete resistance against a malicious server requires a separately distributed, signed client app or browser extension. |
| Offline password guessing after DB dump | Deterministic `PBKDF2-SHA256` derivation means strong user passwords remain essential; there is no Double Ratchet / Forward Secrecy yet. |
| Server-side metadata | Room names, membership, timestamps, message counts, file sizes, emoji reactions, and profile photos remain visible to the server. |
| Forged TLS certificate MITM | Always deploy behind HTTPS with HSTS enabled (`DJANGO_SECURE_SSL=True`). |

---

## فارسی

### معرفی

**خیر** یک پیام‌رسان خودمیزبان با تمرکز بر حریم خصوصی است. پیام‌ها، محتوای فایل‌ها، **نام واقعی فایل‌ها** و تماس‌های صوتی و تصویری پیش از ارسال در مرورگر به‌صورت سرتاسری (End-to-End) رمزنگاری می‌شوند؛ به‌طوری که ادمین جنگو یا دامپ خواندنی پایگاه داده قادر به خواندن محتوا نیست.

### امکانات

- رمزنگاری سرتاسری پیام‌های متنی (NaCl Box: X25519 + XSalsa20-Poly1305 + AES-GCM 256)
- اشتراک‌گذاری رمزنگاری‌شده فایل‌ها (عکس، ویدیو، صوت، موسیقی و سند) همراه با **رمزنگاری نام واقعی فایل** داخل `meta_enc` (فقط نام جایگزین مثل `file.enc` روی سرور ذخیره می‌شود)
- تماس صوتی و تصویری گروهی و خصوصی با **`livekit-client@2.5.7` خودمیزبان (بدون CDN خارجی)** و رمزنگاری E2EE:
  - حالت تمام‌صفحه استاندارد و سازگار با موبایل و دسکتاپ با تقسیم مساوی تصویر شرکت‌کنندگان و PiP آینه‌ای
  - اعلان لحظه‌ای تماس ورودی از طریق `/ws/notify/` و **Web Push تماس** با دکمه‌های «پیوستن» و «رد کردن» و ورود خودکار از لینک اعلان
  - ذخیره نوع تماس (`audio` / `video`)، تازه‌سازی خودکار کلید اعضا پیش از شروع تماس، پشتیبانی از پیوستن با تأخیر و پایان واقعی تماس (`call_ended`)
- **پین کردن کلید عمومی (TOFU) و کدهای امنیتی (Safety Numbers):** کلید عمومی هر مخاطب در `KeyDB` ذخیره می‌شود؛ اگر کلید کسی روی سرور تغییر کند، ارسال پیام، فایل، رأی و شروع تماس **مسدود** می‌شود تا کاربر اثر انگشت `SHA-256` قبلی و جدید را بررسی و تأیید کند
- گفتگوهای گروهی، خصوصی، پیام‌های ذخیره‌شده، پاسخ، پین، واکنش، نظرسنجی، پخش‌کننده موسیقی و گالری تصاویر
- **رمز اضطراری اختصاصی کاربر:** با ورود با رمز دوم، **فقط آثار، پیام‌ها، فایل‌ها، عکس‌های پروفایل، اشتراک‌های پوش، عضویت‌ها و کلیدهای همان کاربر** پاک می‌شود و داده‌های سایر کاربران دست‌نخورده می‌ماند
- تأیید حساب‌های جدید توسط مدیر (بدون امکان تغییر رمز یا کلید عمومی کاربران در ادمین)
- محدودیت نرخ درخواست (Rate Limiting) برای ورود، ثبت‌نام و تغییر کلید
- اثبات مالکیت کلید خصوصی (proof-of-possession) هنگام تغییر کلید عمومی
- قفل خودکار پس از بی‌فعالیتی، پاک‌سازی فوری رمز خام از `sessionStorage` و انقضای نشست هنگام بستن مرورگر
- بررسی یکپارچگی کد با `SHA-256` برای **۱۹ فایل JS و Service Worker** به‌صورت سخت‌گیرانه (Fail-Closed)
- پشتیبانی کامل از PWA، تم تاریک/روشن و طراحی راست‌به‌چپ فارسی

### رمزنگاری و بهبودهای امنیتی

| لایه | سازوکار |
|---|---|
| هش احراز هویت (اصلی / اضطراری) | PBKDF2-SHA256 با ۱۲۰٬۰۰۰ تکرار در مرورگر + هش امن سمت سرور |
| مشتق‌سازی کلید خصوصی | PBKDF2-SHA256 با ۲۰۰٬۰۰۰ تکرار از رمز عبور + salt یکتای کاربر + نام کاربری |
| جفت‌کلید کاربر | NaCl Box (X25519)؛ تولید در مرورگر و عدم ذخیره روی سرور |
| تغییر کلید عمومی | نیازمند اثبات مالکیت کلید خصوصی با چالش زمان‌دار |
| اعتبارسنجی کلید اعضا | TOFU Key Pinning در `KeyDB` + مقایسه Safety Numbers (`SHA-256`) |
| رمزنگاری پیام، فایل و نام فایل | AES-GCM 256 با IV تصادفی ۹۶ بیتی؛ نام واقعی فایل داخل `meta_enc` |
| تبادل کلید AES | NaCl Box (X25519 + XSalsa20-Poly1305) مجزا برای هر عضو اتاق |
| تماس صوتی و تصویری | WebRTC (DTLS-SRTP) + LiveKit خودمیزبان با E2EE |
| بررسی یکپارچگی کد | تطبیق هش SHA-256 برای ۱۹ فایل JS و `sw.js` (Fail-Closed) |

### نصب و راه‌اندازی

#### ۱. دریافت مخزن

```bash
git clone https://github.com/AmirSaeedGolbazi/Kheyr-secure-messenger
cd Kheyr-secure-messenger
```

#### ۲. ساخت محیط مجازی و نصب وابستگی‌ها

```bash
python -m venv venv
source venv/bin/activate  # در ویندوز: venv\Scripts\activate
pip install django channels daphne django-pwa pillow cryptography
```

#### ۳. تنظیم متغیرهای محیطی

فایل `kheyr_messenger/.env.example` را با نام `kheyr_messenger/.env` کپی و مقادیر واقعی را تنظیم کنید.

> کتابخانه‌های `tweetnacl.min.js` و `livekit-client.umd.min.js` (نسخه `2.5.7`) به‌صورت محلی در `kheyr_messenger/static/js/` قرار دارند و نیازی به دانلود از CDN نیست.

#### ۴. اجرای migrationها، ساخت مدیر، تولید کلید VAPID و هش یکپارچگی

```bash
cd kheyr_messenger
python manage.py migrate
python manage.py createsuperuser
python manage.py set_app_password <admin_username>
python manage.py make_vapid_keys
python manage.py build_integrity
```

#### ۵. اجرای سرور

```bash
python manage.py runserver 3233
```

### ارتقا به نسخه `2.0.0`

```bash
cd kheyr_messenger
python manage.py migrate
python manage.py build_integrity
```

پس از استقرار، کاربران یک بار صفحه را Hard Refresh کنند تا سرویس‌ورکر `kheyr-v6` و فایل‌های جدید فعال شوند.

### محدودیت‌های ذاتی وب در برابر دسترسی cPanel

اگر هکر هم‌زمان دسترسی **نوشتن کامل روی سرور (cPanel / SSH)** و دیتابیس را داشته باشد، چون جاوااسکریپت هر بار از همان سرور بارگذاری می‌شود، می‌تواند فایل‌های JS و هش‌های `CodeIntegrity` داخل دیتابیس را با هم تغییر دهد. این نسخه در برابر ادمین جنگو، دامپ DB، نشت نام فایل‌ها، CDN آلوده و جایگزینی خاموش کلید عمومی (MITM) محافظت می‌کند؛ برای مصونیت کامل در برابر سرور مخرب، کلاینت باید به‌صورت اپلیکیشن مستقل امضاشده (یا افزونه مرورگر) توزیع شود.

### عملکرد رمز اضطراری (Duress Password)

۱. در صفحه‌ی ورود (`/accounts/login/`) به‌جای رمز اصلی، **رمز اضطراری** را وارد کنید.  
۲. سیستم به‌صورت خودکار و اختصاصی **فقط داده‌های همان کاربر** را پاک می‌کند:
- حذف پیام‌ها و فایل‌های ارسال‌شده توسط آن کاربر از سرور و دیسک
- حذف کلید رمزگشایی آن کاربر از پاکت پیام‌های قبلی
- حذف عکس‌های پروفایل، اشتراک‌های پوش و خروج از گروه‌ها و چت‌ها
- چرخش `crypto_salt` و پاک‌سازی `public_key` کاربر
- اطلاعات سایر کاربران بدون تغییر باقی می‌ماند.

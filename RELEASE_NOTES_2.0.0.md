# Kheyr Secure Messenger v2.0.0 | نسخه ۲.۰.۰

**Release Date:** 2026-12-19  
**Tag:** `v2.0.0`

---

## English

**Kheyr 2.0.0** is a major release focused on reliable end-to-end encrypted video/audio calls, real-time call notifications, and stronger client-side security hardening.

### Highlights

#### Video & Audio Calls Overhaul
- **Fixed Fullscreen Mode:** Moved the fullscreen toggle into the dedicated bottom call control bar (`.lk-controls`), removed `.card` hover transforms that broke `position: fixed`, removed the `320px` tile width cap, and added native Fullscreen API + WebKit + `.lk-fullscreen` CSS fallback with `100dvh` sizing and `Escape` key exit.
- **Equal Participant Grid & Local PiP:** Responsive grid layout via `data-count` for desktop and mobile portrait/landscape, mirrored local video PiP inside `.lk-stage`, avatar placeholders when cameras are off, and hidden remote `<audio>` elements.
- **Reliable Call Joining & Lifecycle:**
  - Added `CallSession.call_kind` (`audio` / `video`, migration `chat.0009_callsession_call_kind`) so joining a video call properly enables the camera.
  - Refreshes member public keys before creating a call session to prevent `403 no key for you`.
  - Attaches already-present remote participants and tracks for late joiners, prevents local microphone loopback/echo, handles `ParticipantConnected`, `ParticipantDisconnected`, `TrackUnsubscribed`, `TrackMuted`/`TrackUnmuted`, prevents re-entrant `leave()`, and terminates leaked E2EE Web Workers.
  - Properly calls `end-call-session` on hangup (in private chats or by the group initiator) and broadcasts `call_ended` to clear stale invite banners immediately.

#### Real-Time & Push Call Notifications
- **Registered `/ws/notify/` WebSocket Route:** Connected `UserNotifyConsumer` in `chat/routing.py` so `/rooms/` receives live call invites and room activity.
- **Server-Side Call Signaling & Web Push:** `create_call_session_api` now broadcasts call invites directly over Channels and triggers `fire_call_invite_push` respecting user mute and push settings. Private DM notifications no longer expose internal `user1__user2` room keys.
- **Service Worker (`kheyr-v6`):** Fixed notification title rendering, added `call_invite` push handling with `requireInteraction`, **Join / Dismiss** actions, strict pathname matching in `notificationclick`, and `postMessage` auto-join (`kheyr:join-call`) plus URL deep-link auto-join (`?join_call=<id>&call_kind=<kind>`).
- **Rich Incoming Call Card on `/rooms/`:** Separated call alert throttling from chat message toasts and added a clickable card with direct **Join** and **Dismiss** buttons.

#### Security Hardening
- **Encrypted Filenames:** Real uploaded filenames are now sealed inside the E2EE `meta_enc` (`AES-256-GCM`) envelope. Only generic placeholders (`image.enc`, `video.enc`, `audio.enc`, `voice.enc`, `file.enc`) are sent to the server and stored in the database/Django admin. Legacy plaintext filenames remain fully supported.
- **TOFU Key Pinning & Safety Numbers:** Member public keys are pinned locally in `KeyDB` (IndexedDB). When a key changes on the server, a warning banner appears and sending messages, files, polls, votes, and starting calls are blocked until the user reviews the old vs. new SHA-256 fingerprint in the Safety Numbers modal and explicitly approves it. Safety Numbers are also viewable anytime in the Room Info drawer.
- **Self-Hosted LiveKit Client:** Vendored `livekit-client@2.5.7` locally under `static/js/livekit-client.umd.min.js`, removing the external jsdelivr CDN dependency.
- **Expanded `CodeIntegrity` Coverage:** Expanded SHA-256 manifest verification from 9 to **19 JS/SW files**, including `livekit-client.umd.min.js`, `ui.js`, `media.js`, `tags.js`, `player.js`, `gallery.js`, `voice.js`, `polls.js`, `settings.js`, and `rooms.js`.
- **Additional Server Hardening:** Scoped per-user duress wipe (`wipe_epoch` migration `accounts.0006_customuser_wipe_epoch`), `.env` configuration loader (`.env.example`), rate limiting, proof-of-possession checks on public-key updates, and readonly admin fields for keys and integrity hashes.

### Upgrade Instructions

```bash
cd kheyr_messenger
python manage.py migrate
python manage.py build_integrity
```

Ask users to hard-refresh once after deployment so Service Worker `kheyr-v6` and the updated scripts activate.

### Verification
- `node --check` passed on all updated and vendored JavaScript files.
- `python manage.py build_integrity` updated all 19 SHA-256 hashes.
- `python manage.py test chat accounts`: **52 tests passed** (`0` system check issues).

---

## فارسی

**خیر ۲.۰.۰** یک نسخه مهم با تمرکز بر رفع کامل مشکلات تماس تصویری/صوتی، اعلان‌های تماس و تقویت امنیت سمت کلاینت است.

### مهم‌ترین تغییرات

#### بازطراحی تماس صوتی و تصویری
- **رفع کامل فول‌اسکرین:** دکمه تمام‌صفحه به نوار کنترل تماس (`.lk-controls`) منتقل شد، کلاس `.card` (که با `transform` حالت `fixed` را خراب می‌کرد) حذف شد، محدودیت `max-width: 320px` روی کاشی‌های فول‌اسکرین برداشته شد و پشتیبانی از Fullscreen API استاندارد، WebKit و حالت fallback (`.lk-fullscreen`) با ارتفاع `100dvh` و خروج با `Escape` اضافه شد.
- **چیدمان مساوی شرکت‌کنندگان و PiP تمیز:** شبکه واکنش‌گرا بر اساس `data-count` در دسکتاپ و موبایل، پیش‌نمایش آینه‌ای دوربین خود در گوشه پایین `.lk-stage`، آواتار پیش‌فرض هنگام خاموش بودن دوربین و مخفی‌سازی `<audio>` ریموت.
- **پیوستن پایدار و مدیریت چرخه تماس:**
  - افزودن فیلد `call_kind` به `CallSession` (مایگریشن `chat.0009_callsession_call_kind`) تا هنگام پیوستن به تماس تصویری دوربین به‌درستی روشن شود.
  - تازه‌سازی کلیدهای عمومی اعضا قبل از شروع تماس برای جلوگیری از خطای `403 no key for you`.
  - اتصال خودکار ترک‌های موجود برای کاربرانی که دیرتر جوین می‌شوند، جلوگیری از اکو میکروفون خود، مدیریت کامل رویدادهای اتصال/قطع و خاموش/روشن شدن دوربین، جلوگیری از `leave()` تکراری و خاتمه دادن به `Worker`های E2EE.
  - پایان دادن واقعی به نشست تماس (`end-call-session`) هنگام قطع تماس و ارسال `call_ended` برای بستن فوری بنرهای قدیمی.

#### اعلان‌های لحظه‌ای و Web Push تماس
- **ثبت مسیر `/ws/notify/`:** `UserNotifyConsumer` در `chat/routing.py` ثبت شد تا صفحه گفتگوها اعلان‌های لحظه‌ای تماس و فعالیت اتاق را دریافت کند.
- **ارسال اعلان و Push سمت سرور:** `create_call_session_api` اکنون دعوت تماس را مستقیماً از طریق Channels و `fire_call_invite_push` (با احترام به تنظیمات بی‌صدا و Push کاربر) ارسال می‌کند و در چت خصوصی نام داخلی اتاق نمایش داده نمی‌شود.
- **ارتقای Service Worker (`kheyr-v6`):** اصلاح باگ نمایش `title`، افزودن اعلان `call_invite` با `requireInteraction` و دکمه‌های **«پیوستن به تماس»** و **«رد کردن»**، اصلاح تطبیق مسیر در `notificationclick`، و پشتیبانی از ورود خودکار با `postMessage` و `?join_call=<id>&call_kind=<kind>`.
- **کارت تماس ورودی در `/rooms/`:** جداسازی کنترل تکراری اعلان تماس از پیام‌ها و نمایش کارت تعاملی با دکمه «پیوستن» و «بستن».

#### سخت‌سازی امنیتی
- **رمزنگاری نام فایل‌ها:** نام واقعی فایل‌های آپلودی داخل پاکت رمزنگاری‌شده `meta_enc` (`AES-256-GCM`) قرار می‌گیرد و روی سرور و ادمین جنگو فقط نام‌های جایگزین (`image.enc`، `video.enc`، `audio.enc`، `voice.enc`، `file.enc`) ذخیره می‌شوند (فایل‌های قدیمی با نام ساده همچنان پشتیبانی می‌شوند).
- **TOFU Key Pinning و کدهای امنیتی (Safety Numbers):** کلید عمومی اعضا به‌صورت محلی در `KeyDB` پین می‌شود؛ در صورت تغییر کلید روی سرور، هشدار قرمز نمایش داده شده و ارسال پیام، فایل، نظرسنجی، رأی و شروع تماس تا تأیید صریح اثر انگشت `SHA-256` قبلی و جدید مسدود می‌شود. کدهای امنیتی در کشوی اطلاعات گفتگو هم همیشه قابل مشاهده هستند.
- **میزبانی محلی `livekit-client@2.5.7`:** فایل در `static/js/livekit-client.umd.min.js` قرار گرفت و وابستگی به CDN خارجی حذف شد.
- **گسترش `CodeIntegrity`:** پوشش هش `SHA-256` از ۹ فایل به **۱۹ فایل JS و Service Worker** افزایش یافت.
- **بهبودهای امنیتی سمت سرور:** پاک‌سازی اختصاصی کاربر در رمز اضطراری (`accounts.0006_customuser_wipe_epoch`)، پشتیبانی از `.env` (`.env.example`)، محدودیت نرخ درخواست (Rate Limiting)، اثبات مالکیت کلید هنگام تغییر `public_key` و فقط‌خواندنی کردن فیلدهای حساس در پنل ادمین.

### راهنمای ارتقا

```bash
cd kheyr_messenger
python manage.py migrate
python manage.py build_integrity
```

پس از استقرار، کاربران یک بار صفحه را Hard Refresh کنند تا سرویس‌ورکر `kheyr-v6` و فایل‌های جدید فعال شوند.

### تأیید فنی
- بررسی نحو (`node --check`) روی تمام فایل‌های JS به‌روزشده و محلی بدون خطا.
- به‌روزرسانی کامل هش‌های ۱۹ فایل با `python manage.py build_integrity`.
- اجرای `python manage.py test chat accounts`: تمام **۵۲ تست** با موفقیت پاس شدند.

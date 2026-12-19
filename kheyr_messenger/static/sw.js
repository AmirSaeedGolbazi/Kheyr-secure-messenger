/* Kheyr messenger service worker.
   Pinned code is verified on every boot, so JS/CSS are served network-first:
   a cache-first policy would hand an old chat.js to checkCodeIntegrity() and
   trigger a key wipe. Fonts and icons are immutable and may be served stale. */

const VERSION = 'kheyr-v6';
const ASSET_CACHE = `${VERSION}-assets`;
const PAGE_CACHE = `${VERSION}-pages`;

const IMMUTABLE = [
    '/static/fonts/Vazirmatn-latin.woff2',
    '/static/fonts/Vazirmatn-latin-ext.woff2',
    '/static/fonts/Vazirmatn-arabic.woff2',
    '/static/icons/icon-192.png',
    '/static/icons/icon-512.png',
    '/offline/',
];

self.addEventListener('install', (e) => {
    e.waitUntil(
        caches.open(ASSET_CACHE)
            .then((c) => Promise.all(IMMUTABLE.map((p) => c.add(p).catch(() => null))))
            .then(() => self.skipWaiting())
    );
});

self.addEventListener('activate', (e) => {
    e.waitUntil((async () => {
        const keys = await caches.keys();
        await Promise.all(
            keys.filter((k) => !k.startsWith(VERSION)).map((k) => caches.delete(k))
        );
        await self.clients.claim();
    })());
});

function bypass(req, url) {
    if (req.method !== 'GET') return true;
    if (url.origin !== self.location.origin) return true;
    if (url.pathname === '/serviceworker.js') return true;
    if (url.pathname.startsWith('/api/')) return true;
    if (url.pathname.startsWith('/accounts/api/')) return true;
    if (url.pathname.startsWith('/media/')) return true;
    if (url.pathname.startsWith('/admin/')) return true;
    if (url.pathname.startsWith('/ws/')) return true;
    return false;
}

self.addEventListener('fetch', (e) => {
    const url = new URL(e.request.url);
    if (bypass(e.request, url)) return;

    if (url.pathname.startsWith('/static/')) {
        const immutable = url.pathname.startsWith('/static/fonts/') ||
            url.pathname.startsWith('/static/icons/');
        e.respondWith(immutable ? cacheFirst(e.request) : networkFirst(e.request, ASSET_CACHE));
        return;
    }

    if (e.request.mode === 'navigate') {
        e.respondWith(networkFirst(e.request, PAGE_CACHE, () => offlineFallback()));
    }
});

function cacheFirst(req) {
    return caches.match(req).then((hit) => hit || fetch(req).then((resp) => {
        const copy = resp.clone();
        caches.open(ASSET_CACHE).then((c) => c.put(req, copy));
        return resp;
    }));
}

function networkFirst(req, cacheName, onFailure) {
    // cache:'reload' — pinned code must never come from the HTTP cache; a stale
    // chat.js against fresh hashes would trip checkCodeIntegrity and wipe keys.
    return fetch(new Request(req, { cache: 'reload' })).then((resp) => {
        if (resp.ok) {
            const copy = resp.clone();
            caches.open(cacheName).then((c) => c.put(req, copy));
        }
        return resp;
    }).catch(() => caches.match(req).then((hit) => hit || (onFailure ? onFailure() : Response.error())));
}

function offlineFallback() {
    return caches.match('/offline/').then((hit) => hit || fetch('/offline/'));
}

self.addEventListener('push', (e) => {
    let data = {};
    try { data = e.data ? e.data.json() : {}; } catch (err) { data = {}; }

    const isCall = data.type === 'call_invite';
    const room = data.room_id || null;
    const callSessionId = data.call_session_id || null;
    const callKind = data.call_kind === 'video' ? 'video' : 'audio';
    const title = data.title || 'پیام‌رسان خیر';
    const tag = isCall && room && callSessionId
        ? `kheyr-call-${room}-${callSessionId}`
        : (room ? `kheyr-room-${room}` : 'kheyr');
    const url = data.url || (
        isCall && room && callSessionId
            ? `/rooms/${room}/?join_call=${callSessionId}&call_kind=${callKind}`
            : (room ? `/rooms/${room}/` : '/rooms/')
    );

    const options = {
        tag,
        renotify: true,
        body: data.body || (isCall ? 'تماس ورودی جدید' : 'پیام جدید دارید.'),
        icon: '/static/icons/icon-192.png',
        badge: '/static/icons/icon-192.png',
        dir: 'rtl',
        lang: 'fa',
        data: {
            type: isCall ? 'call_invite' : 'message',
            room_id: room,
            call_session_id: callSessionId,
            call_kind: callKind,
            url,
        },
        vibrate: isCall ? [220, 100, 220, 100, 220] : [80, 40, 80],
        requireInteraction: isCall,
    };

    if (isCall && room && callSessionId) {
        options.actions = [
            { action: 'join', title: 'پیوستن به تماس' },
            { action: 'dismiss', title: 'رد کردن' },
        ];
    } else if (room) {
        options.actions = [{ action: 'reply', title: 'باز کردن' }];
    }

    e.waitUntil(self.registration.showNotification(title, options));
});

self.addEventListener('notificationclick', (e) => {
    e.notification.close();
    if (e.action === 'dismiss') return;

    const info = e.notification.data || {};
    const room = info.room_id;
    const isCall = info.type === 'call_invite' && room && info.call_session_id;
    const roomPath = room ? `/rooms/${room}/` : '/rooms/';
    const target = info.url || (
        isCall
            ? `${roomPath}?join_call=${info.call_session_id}&call_kind=${info.call_kind === 'video' ? 'video' : 'audio'}`
            : roomPath
    );

    e.waitUntil((async () => {
        const all = await self.clients.matchAll({ type: 'window', includeUncontrolled: true });
        for (const client of all) {
            if (!('focus' in client)) continue;
            let sameRoom = false;
            try {
                sameRoom = new URL(client.url).pathname === roomPath;
            } catch (err) {
                sameRoom = false;
            }
            if (sameRoom) {
                await client.focus();
                if (isCall) {
                    client.postMessage({
                        type: 'kheyr:join-call',
                        room_id: Number(room),
                        call_session_id: Number(info.call_session_id),
                        call_kind: info.call_kind === 'video' ? 'video' : 'audio',
                    });
                }
                return client;
            }
        }
        for (const client of all) {
            if ('navigate' in client && 'focus' in client) {
                await client.navigate(target);
                return client.focus();
            }
        }
        return self.clients.openWindow(target);
    })());
});

/* ============================================================
   Rooms list — live previews, unread badges, clean call alerts
   ============================================================ */
(function () {
    'use strict';

    const KIND_LABEL = {
        image: 'عکس', video: 'ویدیو', voice: 'پیام صوتی', audio: 'موسیقی',
        file: 'فایل', poll: 'نظرسنجی', deleted: 'پیام حذف شد',
    };

    let rows = [];
    let summary = null;
    let keyPair = null;
    let filter = 'all';
    let query = '';
    let notifyWs = null;

    // Track shown call notifications and last toast time to prevent spam
    const shownCallAlerts = new Set();
    const callAlertEls = new Map();
    const seenMessageIds = new Set();
    let lastToastAt = 0;
    let lastCallAlertAt = 0;

    function rowEl(a) { return a.closest('.chat-row'); }

    function matches(r) {
        const name = (r.dataset.name || '').toLowerCase();
        if (query && !name.includes(query)) return false;
        if (filter === 'unread') return r._unread > 0 && !r._archived;
        if (filter === 'group') return r.dataset.kind === 'group';
        if (filter === 'private') return r.dataset.kind === 'private';
        if (filter === 'archived') return !!r._archived;
        return !r._archived;
    }

    function paint(r) {
        const holder = r.closest('li') || r;
        const hide = !matches(r);
        holder.style.display = hide ? 'none' : '';
        if (hide) return;

        const list = UI.q('.end', r);
        if (!list) return;
        const badges = UI.q('.badges', list);
        const time = UI.q('.time', list);

        let chips = '';
        if (r._muted) chips += UI.icon('bell-off');
        if (r._pinned) chips += UI.icon('pin');
        badges.innerHTML = chips;

        time.textContent = r._ts ? UI.ago(r._ts) : '';
        const prev = UI.q('.prev', r);
        let b = UI.q('.unread', prev);
        if (r._unread > 0) {
            if (!b) {
                b = document.createElement('span');
                b.className = 'badge unread';
                b.style.marginInlineStart = '6px';
                prev.appendChild(b);
            }
            b.textContent = UI.fa(r._unread);
        } else if (b) b.remove();
    }

    function reorderRows() {
        const list = UI.q('#rooms-list');
        if (!list) return;
        rows.forEach(r => {
            const li = r.closest('li');
            if (li) { li._row = r; if (!li.isConnected) list.appendChild(li); }
        });
        const items = rows.map(r => r.closest('li')).filter(Boolean);
        const rank = (r) => (r._pinned ? 0 : r._archived ? 2 : 1);
        const lastId = (r) => (r._last ? r._last.id : 0);
        items.sort((a, b) => (rank(a._row) - rank(b._row)) || (lastId(b._row) - lastId(a._row)));
        items.forEach(li => list.appendChild(li));
    }

    let pressTimer = null, pressHeld = false, pressFrom = null;

    function closeRoomMenu() {
        const m = UI.q('#room-menu');
        if (m) m.classList.remove('show');
    }

    function openRoomMenu(r, x, y) {
        const menu = UI.q('#room-menu');
        if (!menu) return;
        const name = UI.q('.name', r);
        const items = [
            ['pin', r._pinned ? 'برداشتن پین از بالای لیست' : 'پین در بالای لیست', 'pin'],
            ['mute', r._muted ? 'لغو بی‌صدا' : 'بی‌صدا کردن', r._muted ? 'bell' : 'bell-off'],
            ['archive', r._archived ? 'خروج از بایگانی' : 'بایگانی کردن', 'archive'],
        ];
        if (r._unread > 0) items.push(['read', 'علامت‌گذاری به‌عنوان خوانده‌شده', 'check']);

        menu.innerHTML = '';
        const head = document.createElement('div');
        head.className = 'ctx-head';
        head.textContent = name ? name.textContent.trim() : '';
        menu.appendChild(head);
        items.forEach(([act, label, ic]) => {
            const b = document.createElement('button');
            b.type = 'button';
            b.dataset.a = act;
            b.innerHTML = UI.icon(ic);
            const span = document.createElement('span');
            span.textContent = label;
            b.appendChild(span);
            menu.appendChild(b);
        });

        const pad = 10;
        const w = menu.offsetWidth, h = menu.offsetHeight;
        menu.style.left = Math.max(pad, Math.min(window.innerWidth - w - pad, x)) + 'px';
        menu.style.top = Math.max(pad, Math.min(window.innerHeight - h - pad, y)) + 'px';
        menu.classList.add('show');

        menu.onclick = async (e) => {
            const b = e.target.closest('button[data-a]');
            if (!b) return;
            closeRoomMenu();
            const id = r.dataset.roomId;
            try {
                if (b.dataset.a === 'read') {
                    const res = await UI.postJSON(`/api/room/${id}/read/`, {});
                    if (res.status !== 200) throw new Error('read');
                } else {
                    const patch = {};
                    if (b.dataset.a === 'pin') patch.pinned = !r._pinned;
                    if (b.dataset.a === 'mute') patch.muted = !r._muted;
                    if (b.dataset.a === 'archive') patch.archived = !r._archived;
                    const res = await UI.postJSON(`/api/room/${id}/prefs/`, patch);
                    if (res.status !== 200) throw new Error('prefs');
                }
                await load();
            } catch (err) { UI.toast('اعمال نشد', 'err'); }
        };
    }

    function wireRowMenu(r) {
        r.addEventListener('contextmenu', (e) => {
            e.preventDefault();
            pressHeld = false;
            clearTimeout(pressTimer);
            openRoomMenu(r, e.clientX, e.clientY);
        });
        r.addEventListener('pointerdown', (e) => {
            if (e.button !== 0) return;
            pressHeld = false;
            pressFrom = { x: e.clientX, y: e.clientY };
            clearTimeout(pressTimer);
            pressTimer = setTimeout(() => {
                pressHeld = true;
                openRoomMenu(r, e.clientX, e.clientY);
                if (navigator.vibrate) navigator.vibrate(12);
            }, 480);
        });
        const cancel = () => { clearTimeout(pressTimer); pressFrom = null; };
        r.addEventListener('pointerup', cancel);
        r.addEventListener('pointercancel', cancel);
        r.addEventListener('pointerleave', cancel);
        r.addEventListener('pointermove', (e) => {
            if (!pressFrom) return;
            if (Math.abs(e.clientX - pressFrom.x) > 10 || Math.abs(e.clientY - pressFrom.y) > 10) cancel();
        });
        r.addEventListener('click', (e) => {
            if (!pressHeld) return;
            pressHeld = false;
            e.preventDefault();
            e.stopPropagation();
        });
    }

    async function decryptPreview(last) {
        if (!last) return { text: 'هنوز پیامی نیست', mine: false };
        const mine = Number(last.sender_id) === Number(window.APP.me.id);
        const who = mine ? 'شما: ' : (last.sender_username + ': ');
        if (last.kind === 'deleted') return { text: 'پیام حذف‌شده', mine };
        if (KIND_LABEL[last.kind] && last.kind !== 'text') {
            const isPlaceholder = /^(enc\.bin|file\.bin|(image|video|audio|voice|file)\.enc)$/i.test(String(last.file_name || '').trim());
            if (last.file_name && last.kind === 'file' && !isPlaceholder) return { text: '📎 ' + last.file_name, mine };
            return { text: KIND_LABEL[last.kind], mine };
        }
        try {
            let plain = await CryptoHelpers.decryptMessage(last, keyPair, window.APP.me.id);
            const p = Polls.parse(plain);
            if (p && p.t === 'poll') plain = p.q;
            if (p && p.t === 'vote') return { text: 'رأی به گزینه ' + UI.fa((p.v || 0) + 1), mine };
            plain = String(plain).replace(/\s+/g, ' ').trim();
            return { text: who + (plain.slice(0, 70) || KIND_LABEL[last.kind] || ''), mine };
        } catch (e) {
            return { text: '🔒 پیام رمزنگاری‌شده', mine };
        }
    }

    async function hydrateRowPreview(r) {
        const p = UI.q('.prev', r);
        if (!p) return;
        if (!UI.prefs.show_previews) {
            p.classList.remove('loading');
            p.textContent = 'پیام جدید';
            return;
        }
        if (!r._last) {
            p.classList.remove('loading');
            p.textContent = '—';
            return;
        }
        const { text } = await decryptPreview(r._last);
        p.classList.remove('loading');
        p.textContent = text;
    }

    async function hydratePreviews() {
        for (const r of rows) {
            await hydrateRowPreview(r);
        }
    }

    async function load() {
        let data;
        try { data = await UI.getJSON('/api/rooms/summary/'); }
        catch (e) { return; }
        summary = {};
        rows.forEach(r => { r._last = null; r._unread = 0; r._muted = false; r._pinned = false; r._archived = false; r._ts = ''; });

        (data.rooms || []).forEach(room => {
            const link = UI.q('.chat-row[data-room-id="' + room.id + '"]');
            summary[room.id] = room;
            if (!link) return;
            const r = rowEl(link);
            r._unread = room.unread; r._muted = room.muted; r._pinned = room.pinned;
            r._archived = room.archived; r._last = room.last;
            r._ts = room.last ? room.last.timestamp : '';
            paint(r);
        });

        reorderRows();
        await hydratePreviews();
        rows.forEach(paint);
    }

    function dismissCallAlert(key) {
        const el = callAlertEls.get(key);
        if (!el) return;
        callAlertEls.delete(key);
        el.classList.remove('show');
        setTimeout(() => el.remove(), 300);
    }

    async function showSingleCallAlert(evt) {
        if (!evt || !evt.call_session_id) return;
        if (Number(evt.from) === Number(window.APP.me.id)) return;

        const key = `${evt.room_id}:${evt.call_session_id}`;
        if (shownCallAlerts.has(key)) return;
        shownCallAlerts.add(key);

        const now = Date.now();
        if (now - lastCallAlertAt < 800) return;
        lastCallAlertAt = now;

        const isVideo = evt.call_kind === 'video';
        const label = isVideo ? 'تماس تصویری' : 'تماس صوتی';
        const targetUrl = `/rooms/${evt.room_id}/?join_call=${evt.call_session_id}&call_kind=${isVideo ? 'video' : 'audio'}`;
        const subtitle = evt.is_group && evt.room_name
            ? `${evt.from_username} در گروه «${evt.room_name}»`
            : `از طرف ${evt.from_username || ''}`;

        if (UI.prefs.sounds !== false) UI.ping('recv');

        const host = UI.q('#toast-host');
        if (host) {
            const card = document.createElement('div');
            card.className = 'toast call-alert';
            card.innerHTML =
                `<span class="call-alert-icon">${UI.icon(isVideo ? 'camera' : 'phone')}</span>` +
                `<div class="call-alert-body">` +
                `<strong>${UI.esc(label)}</strong>` +
                `<span>${UI.esc(subtitle)}</span>` +
                `</div>` +
                `<div class="call-alert-actions">` +
                `<a class="btn btn-primary btn-sm" href="${targetUrl}">پیوستن</a>` +
                `<button type="button" class="btn btn-ghost btn-sm" data-dismiss="1">بستن</button>` +
                `</div>`;
            const closeBtn = card.querySelector('[data-dismiss]');
            if (closeBtn) closeBtn.addEventListener('click', () => dismissCallAlert(key));
            host.appendChild(card);
            callAlertEls.set(key, card);
            requestAnimationFrame(() => card.classList.add('show'));
            setTimeout(() => dismissCallAlert(key), 25000);
        } else {
            UI.toast(`${label} — ${subtitle}`, 'info', 6000);
        }

        if (document.hidden && typeof Notification !== 'undefined' && Notification.permission === 'granted') {
            const title = `${label} از ${evt.from_username || ''}`;
            const body = evt.is_group && evt.room_name
                ? `${evt.from_username} در گروه «${evt.room_name}» تماس گرفته است`
                : `${evt.from_username} در حال ${label} با شما است`;
            try {
                const reg = UI.sw && (await UI.sw.reg());
                if (reg && reg.showNotification) {
                    await reg.showNotification(title, {
                        body,
                        icon: '/static/icons/icon-192.png',
                        badge: '/static/icons/icon-192.png',
                        tag: `kheyr-call-${key}`,
                        requireInteraction: true,
                        dir: 'rtl',
                        lang: 'fa',
                        data: {
                            type: 'call_invite',
                            room_id: Number(evt.room_id),
                            call_session_id: Number(evt.call_session_id),
                            call_kind: isVideo ? 'video' : 'audio',
                            url: targetUrl,
                        },
                        actions: [
                            { action: 'join', title: 'پیوستن به تماس' },
                            { action: 'dismiss', title: 'رد کردن' },
                        ],
                    });
                } else {
                    const n = new Notification(`پیام‌رسان خیر — ${label}`, {
                        body,
                        icon: '/static/icons/icon-192.png',
                        tag: `kheyr-call-${key}`,
                        requireInteraction: true,
                    });
                    n.onclick = () => {
                        window.focus();
                        location.href = targetUrl;
                    };
                }
            } catch (e) {}
        }
    }

    async function handleLiveActivity(evt) {
        if (!evt) return;
        if (evt.type === 'call_invite') {
            await showSingleCallAlert(evt);
            return;
        }
        if (evt.type === 'call_ended') {
            const key = `${evt.room_id}:${evt.call_session_id}`;
            dismissCallAlert(key);
            shownCallAlerts.delete(key);
            return;
        }
        if (evt.type !== 'room_activity' || !evt.message) return;
        const msg = evt.message;
        if (msg.id && seenMessageIds.has(msg.id)) return;
        if (msg.id) seenMessageIds.add(msg.id);

        const link = UI.q('.chat-row[data-room-id="' + evt.room_id + '"]');
        if (!link) {
            await load();
            return;
        }
        const r = rowEl(link);
        const isMine = Number(msg.sender_id) === Number(window.APP.me.id);
        r._last = msg;
        r._ts = msg.timestamp || new Date().toISOString();
        if (!isMine && !r._archived) {
            r._unread = (r._unread || 0) + 1;
            if (UI.prefs.sounds !== false && !r._muted && Date.now() - lastToastAt > 1500) {
                lastToastAt = Date.now();
                UI.ping('recv');
            }
        }
        await hydrateRowPreview(r);
        reorderRows();
        rows.forEach(paint);
    }

    function connectNotifyWs() {
        if (notifyWs && (notifyWs.readyState === WebSocket.OPEN || notifyWs.readyState === WebSocket.CONNECTING)) {
            return;
        }
        const proto = location.protocol === 'https:' ? 'wss' : 'ws';
        notifyWs = new WebSocket(`${proto}://${location.host}/ws/notify/`);
        notifyWs.onmessage = (e) => {
            let d;
            try { d = JSON.parse(e.data); } catch (err) { return; }
            handleLiveActivity(d);
        };
        notifyWs.onclose = () => {
            setTimeout(connectNotifyWs, 4000);
        };
    }

    function wireCreateCard() {
        const ov = UI.q('#create-group-overlay');
        const open = UI.q('#btn-open-create');
        const close = UI.q('#btn-close-create');
        const cancel = UI.q('#btn-cancel-create');
        if (!ov) return;
        const show = () => {
            ov.classList.add('show');
            setTimeout(() => {
                const name = UI.q('#id_name');
                if (name) name.focus();
            }, 80);
        };
        const hide = () => ov.classList.remove('show');
        if (open) open.addEventListener('click', show);
        if (close) close.addEventListener('click', hide);
        if (cancel) cancel.addEventListener('click', hide);
        ov.addEventListener('click', (e) => { if (e.target === ov) hide(); });
        document.addEventListener('keydown', (e) => {
            if (e.key === 'Escape' && ov.classList.contains('show')) hide();
        });
    }

    function wire() {
        const search = UI.q('#rooms-search');
        if (search) search.addEventListener('input', () => {
            query = search.value.trim().toLowerCase();
            rows.forEach(paint);
        });

        const seg = UI.q('#rooms-filter');
        if (seg) seg.addEventListener('click', (e) => {
            const b = e.target.closest('button[data-f]');
            if (!b) return;
            UI.qa('button', seg).forEach(x => x.classList.remove('active'));
            b.classList.add('active');
            filter = b.dataset.f;
            rows.forEach(paint);
        });

        const swatches = UI.q('#avatar-swatches');
        if (swatches) swatches.addEventListener('click', (e) => {
            const s = e.target.closest('.swatch');
            if (!s) return;
            UI.qa('.swatch', swatches).forEach(x => x.classList.remove('sel'));
            s.classList.add('sel');
            const inp = UI.q('#avatar-color-input');
            if (inp) inp.value = s.dataset.c;
        });

        const pick = UI.q('#member-pick');
        const members = UI.q('#members-input');
        if (pick && members) pick.addEventListener('click', (e) => {
            const c = e.target.closest('.chip');
            if (!c) return;
            c.classList.toggle('sel');
            members.value = UI.qa('.chip.sel', pick).map(x => x.dataset.id).join(',');
        });

        const form = UI.q('#create-group-form');
        if (form) form.addEventListener('submit', (e) => {
            if (!UI.q('#members-input').value) {
                e.preventDefault();
                UI.toast('حداقل یک عضو را انتخاب کنید', 'err');
            }
        });

        rows.forEach(wireRowMenu);
        document.addEventListener('click', (e) => {
            const menu = UI.q('#room-menu');
            if (menu && menu.classList.contains('show') && !e.target.closest('#room-menu')) closeRoomMenu();
        });
        window.addEventListener('scroll', closeRoomMenu, { passive: true });

        window.addEventListener('focus', () => { if (summary) load(); });
    }

    async function boot() {
        const list = UI.q('#rooms-list');
        if (!list) return;
        wireCreateCard();
        rows = UI.qa('.chat-row[data-room-id]', list);
        rows.forEach(r => { r._unread = 0; r._muted = false; r._pinned = false; r._archived = false; });
        if (!rows.length) return;

        if (!(await UI.ready)) return;
        try { keyPair = await UI.unlock({ prompt: false }); }
        catch (e) { keyPair = null; }

        wire();
        await load();
        connectNotifyWs();
        setInterval(() => { if (!document.hidden && summary) load(); }, 6000);
        if (!keyPair) {
            rows.forEach(r => {
                const p = UI.q('.prev', r);
                if (p) { p.classList.remove('loading'); p.textContent = '🔒 برای دیدن پیش‌نمایش وارد شوید'; }
            });
        }
    }

    if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', boot);
    else boot();
})();
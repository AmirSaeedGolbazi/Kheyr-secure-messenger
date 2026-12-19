const GroupCallE2EE = {
    room: null,
    worker: null,
    active: false,
    callSessionId: null,
    _leaving: false,
    onStateChange: null,
    onParticipantsChange: null,

    _tileId(identity) {
        return 'lk-remote-' + String(identity || 'peer').replace(/[^a-zA-Z0-9_-]/g, '_');
    },

    _displayName(participant) {
        const raw = (participant && (participant.name || participant.identity)) || 'کاربر';
        return raw.replace(/^user_\d+_/, '');
    },

    async join({ token, url, encryptedKeyObj, myKeyPair, callSessionId, video = false,
                 onStateChange, onParticipantsChange }) {
        if (this.room || this.active) {
            await this.leave();
        }
        this.onStateChange = onStateChange || (() => {});
        this.onParticipantsChange = onParticipantsChange || (() => {});
        this.callSessionId = callSessionId;
        this._leaving = false;
        this.onStateChange('connecting');

        let room = null;
        let worker = null;

        try {
            if (typeof LivekitClient === 'undefined') {
                throw new Error('LiveKit SDK بارگذاری نشده است');
            }
            if (typeof LivekitClient.ExternalE2EEKeyProvider === 'undefined') {
                throw new Error('LiveKit SDK از E2EE پشتیبانی نمی‌کند');
            }
            if (!encryptedKeyObj || !encryptedKeyObj.sender_pub || !encryptedKeyObj.nonce || !encryptedKeyObj.box) {
                throw new Error('کلید رمزگشایی تماس نامعتبر است');
            }

            const theirPub = CryptoHelpers.publicKeyFromB64(encryptedKeyObj.sender_pub);
            const theirNonce = new Uint8Array(CryptoHelpers.unb64(encryptedKeyObj.nonce));
            const boxed = new Uint8Array(CryptoHelpers.unb64(encryptedKeyObj.box));
            const rawAes = nacl.box.open(boxed, theirNonce, theirPub, myKeyPair.secretKey);
            if (!rawAes) throw new Error('رمزگشایی کلید تماس ناموفق بود');

            let aesB64 = '';
            for (let i = 0; i < rawAes.length; i++) aesB64 += String.fromCharCode(rawAes[i]);
            aesB64 = btoa(aesB64);

            const keyProvider = new LivekitClient.ExternalE2EEKeyProvider();
            await keyProvider.setKey(aesB64);

            worker = new Worker('/static/js/e2ee-worker.js');
            room = new LivekitClient.Room({
                adaptiveStream: true,
                dynacast: true,
                e2ee: {
                    keyProvider,
                    worker,
                },
            });

            this.room = room;
            this.worker = worker;

            const RE = LivekitClient.RoomEvent || {};
            if (RE.ParticipantConnected) {
                room.on(RE.ParticipantConnected, (participant) => {
                    this._ensureRemoteTile(participant);
                    this.onParticipantsChange();
                });
            }
            if (RE.ParticipantDisconnected) {
                room.on(RE.ParticipantDisconnected, (participant) => {
                    this._removeRemoteTile(participant);
                    this.onParticipantsChange();
                });
            }
            if (RE.TrackSubscribed) {
                room.on(RE.TrackSubscribed, (track, pub, participant) => {
                    this._attachTrack(track, pub, participant);
                    this.onParticipantsChange();
                });
            }
            if (RE.TrackUnsubscribed) {
                room.on(RE.TrackUnsubscribed, (track, pub, participant) => {
                    this._detachTrack(track, pub, participant);
                    this.onParticipantsChange();
                });
            }
            if (RE.TrackMuted) {
                room.on(RE.TrackMuted, (pub, participant) => {
                    if (participant === room.localParticipant) this._attachLocal(participant);
                    else this._syncTileMediaState(participant);
                });
            }
            if (RE.TrackUnmuted) {
                room.on(RE.TrackUnmuted, (pub, participant) => {
                    if (participant === room.localParticipant) this._attachLocal(participant);
                    else this._syncTileMediaState(participant);
                });
            }
            if (RE.LocalTrackPublished) {
                room.on(RE.LocalTrackPublished, () => this._attachLocal(room.localParticipant));
            }
            if (RE.LocalTrackUnpublished) {
                room.on(RE.LocalTrackUnpublished, () => this._attachLocal(room.localParticipant));
            }
            if (RE.Disconnected) {
                room.on(RE.Disconnected, () => {
                    if (!this._leaving) this.leave();
                });
            }

            await room.connect(url, token, { autoSubscribe: true });
            this.active = true;

            if (typeof room.startAudio === 'function') {
                room.startAudio().catch(() => {});
            }

            // Attach already-present remote participants and tracks (important for late joiners)
            if (room.remoteParticipants) {
                for (const participant of room.remoteParticipants.values()) {
                    this._ensureRemoteTile(participant);
                    const pubs = typeof participant.getTrackPublications === 'function'
                        ? participant.getTrackPublications()
                        : [];
                    for (const pub of pubs) {
                        if (pub && pub.track && pub.isSubscribed !== false) {
                            this._attachTrack(pub.track, pub, participant);
                        }
                    }
                    this._syncTileMediaState(participant);
                }
            }

            const local = room.localParticipant;
            try {
                await local.setMicrophoneEnabled(true);
            } catch (e) {
                console.warn('mic enable failed:', e);
            }
            if (video) {
                try {
                    await local.setCameraEnabled(true);
                } catch (e) {
                    console.warn('cam enable failed:', e);
                }
            }
            this._attachLocal(local);

            this.onParticipantsChange();
            this.onStateChange('connected');
        } catch (err) {
            this._cleanupResources(room, worker);
            this.room = null;
            this.worker = null;
            this.active = false;
            this.callSessionId = null;
            this.onStateChange('idle');
            throw err;
        }
    },

    _cleanupResources(room, worker) {
        if (room) {
            try { room.disconnect(); } catch (e) {}
        }
        if (worker) {
            try { worker.terminate(); } catch (e) {}
        }
        const c = document.getElementById('lk-remote-container');
        if (c) c.innerHTML = '';
        const lb = document.getElementById('lk-local-box');
        if (lb) {
            lb.querySelectorAll('audio,video').forEach((el) => el.remove());
            lb.classList.remove('has-video');
        }
    },

    _ensureRemoteTile(participant) {
        const container = document.getElementById('lk-remote-container');
        if (!container || !participant) return null;
        const id = this._tileId(participant.identity);
        let box = document.getElementById(id);
        if (!box) {
            box = document.createElement('div');
            box.id = id;
            box.className = 'lk-tile';
            box.dataset.identity = participant.identity || '';

            const displayName = this._displayName(participant);
            const ph = document.createElement('div');
            ph.className = 'lk-avatar-ph';
            const circle = document.createElement('div');
            circle.className = 'lk-avatar-circle';
            circle.textContent = (displayName || '?').slice(0, 1).toUpperCase();
            ph.appendChild(circle);
            box.appendChild(ph);

            const label = document.createElement('div');
            label.className = 'lk-label';
            label.textContent = displayName;
            box.appendChild(label);

            container.appendChild(box);
        }
        return box;
    },

    _removeRemoteTile(participant) {
        if (!participant) return;
        const box = document.getElementById(this._tileId(participant.identity));
        if (box) {
            box.querySelectorAll('video,audio').forEach((el) => el.remove());
            box.remove();
        }
    },

    _syncTileMediaState(participant) {
        if (!participant) return;
        const box = document.getElementById(this._tileId(participant.identity));
        if (!box) return;
        let hasLiveVideo = false;
        const vids = box.querySelectorAll('video');
        if (vids.length > 0) {
            const pubs = typeof participant.getTrackPublications === 'function'
                ? Array.from(participant.getTrackPublications())
                : [];
            const camPub = pubs.find((p) => p && p.track && p.track.kind === 'video' && !p.isMuted);
            hasLiveVideo = !!camPub;
        }
        box.classList.toggle('has-video', hasLiveVideo);
    },

    _attachLocal(p) {
        const box = document.getElementById('lk-local-box');
        if (!box || !p) return;
        box.querySelectorAll('audio,video').forEach((el) => el.remove());
        let hasVideo = false;
        const pubs = typeof p.getTrackPublications === 'function' ? p.getTrackPublications() : [];
        for (const pub of pubs) {
            const t = pub && pub.track;
            // Never attach local microphone audio to prevent feedback/echo.
            if (t && t.kind === 'video' && !pub.isMuted) {
                const el = t.attach();
                el.muted = true;
                el.autoplay = true;
                el.playsInline = true;
                el.setAttribute('playsinline', '');
                el.className = t.source === 'camera' ? 'lk-local-video lk-mirror' : 'lk-local-video';
                box.appendChild(el);
                hasVideo = true;
                break;
            }
        }
        box.classList.toggle('has-video', hasVideo);
    },

    _attachTrack(track, pub, participant) {
        if (!track || !participant) return;
        const box = this._ensureRemoteTile(participant);
        if (!box) return;

        const sid = (pub && pub.trackSid) || track.sid || '';
        if (sid && box.querySelector(`[data-track-sid="${sid}"]`)) {
            this._syncTileMediaState(participant);
            return;
        }

        const el = track.attach();
        if (sid) el.dataset.trackSid = sid;

        if (track.kind === 'audio') {
            el.autoplay = true;
            el.style.display = 'none';
            box.appendChild(el);
            if (this.room && typeof this.room.startAudio === 'function') {
                this.room.startAudio().catch(() => {});
            }
        } else if (track.kind === 'video') {
            el.autoplay = true;
            el.playsInline = true;
            el.setAttribute('playsinline', '');
            el.className = 'lk-remote-video';
            box.insertBefore(el, box.firstChild);
        }
        this._syncTileMediaState(participant);
    },

    _detachTrack(track, pub, participant) {
        if (track && typeof track.detach === 'function') {
            track.detach().forEach((el) => el.remove());
        } else if (pub && pub.trackSid) {
            const box = participant && document.getElementById(this._tileId(participant.identity));
            if (box) box.querySelectorAll(`[data-track-sid="${pub.trackSid}"]`).forEach((el) => el.remove());
        }
        if (participant) this._syncTileMediaState(participant);
    },

    async leave() {
        if (this._leaving) return;
        this._leaving = true;
        const room = this.room;
        const worker = this.worker;
        this.room = null;
        this.worker = null;
        this.active = false;
        this.callSessionId = null;

        if (room) {
            try { await room.disconnect(); } catch (e) {}
        }
        if (worker) {
            try { worker.terminate(); } catch (e) {}
        }
        const c = document.getElementById('lk-remote-container');
        if (c) c.innerHTML = '';
        const lb = document.getElementById('lk-local-box');
        if (lb) {
            lb.querySelectorAll('audio,video').forEach((el) => el.remove());
            lb.classList.remove('has-video');
        }
        this._leaving = false;
        if (this.onStateChange) this.onStateChange('idle');
    },

    isMicEnabled() {
        return !!(this.room && this.room.localParticipant && this.room.localParticipant.isMicrophoneEnabled);
    },

    isCamEnabled() {
        return !!(this.room && this.room.localParticipant && this.room.localParticipant.isCameraEnabled);
    },

    async toggleMic() {
        if (!this.room || !this.room.localParticipant) return false;
        const p = this.room.localParticipant;
        const next = !p.isMicrophoneEnabled;
        await p.setMicrophoneEnabled(next);
        return next;
    },

    async toggleCam() {
        if (!this.room || !this.room.localParticipant) return false;
        const p = this.room.localParticipant;
        const next = !p.isCameraEnabled;
        await p.setCameraEnabled(next);
        this._attachLocal(p);
        return next;
    },
};

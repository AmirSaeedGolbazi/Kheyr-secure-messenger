import json
import threading
import urllib.error


def fire_new_message_push(room, sender):
    t = threading.Thread(target=_send_all, args=(room.id, sender.id, sender.username),
                         daemon=True)
    t.start()


def fire_call_invite_push(room, sender, session_id, call_kind='audio'):
    kind = 'video' if call_kind == 'video' else 'audio'
    t = threading.Thread(
        target=_send_call_all,
        args=(room.id, sender.id, sender.username, int(session_id), kind),
        daemon=True,
    )
    t.start()


def _send_all(room_id, sender_id, sender_username):
    from .models import Room, PushKeys, PushSubscription, RoomPrefs
    try:
        keys = PushKeys.current()
        if not keys.private_pem or not keys.public_key:
            return
        room = Room.objects.get(id=room_id)
        subs = PushSubscription.objects.filter(
            user__in=room.members.exclude(id=sender_id)
        ).select_related('user')
        prefs = {p.user_id: p for p in RoomPrefs.objects.filter(room=room)}
        is_dm = not room.is_group and room.kind != Room.KIND_SAVED
        for sub in subs:
            pref = prefs.get(sub.user_id)
            if pref and pref.muted:
                continue
            settings_obj = getattr(sub.user, 'ui_settings', None)
            if not settings_obj or not settings_obj.push_on:
                continue
            payload = json.dumps({
                'title': sender_username if is_dm else room.name,
                'body': f'پیام جدید از {sender_username}',
                'room_id': room.id,
            })
            try:
                from .webpush_min import send_push
                send_push(sub.endpoint, sub.keys, payload,
                          keys.private_pem, keys.public_key)
            except urllib.error.HTTPError as exc:
                if exc.code in (404, 410):
                    sub.delete()
            except Exception:
                pass
    except Exception:
        pass


def _send_call_all(room_id, sender_id, sender_username, session_id, call_kind):
    from .models import Room, PushKeys, PushSubscription, RoomPrefs
    try:
        keys = PushKeys.current()
        if not keys.private_pem or not keys.public_key:
            return
        room = Room.objects.get(id=room_id)
        subs = PushSubscription.objects.filter(
            user__in=room.members.exclude(id=sender_id)
        ).select_related('user')
        prefs = {p.user_id: p for p in RoomPrefs.objects.filter(room=room)}
        is_group = bool(room.is_group)
        label = 'تماس تصویری' if call_kind == 'video' else 'تماس صوتی'
        for sub in subs:
            pref = prefs.get(sub.user_id)
            if pref and pref.muted:
                continue
            settings_obj = getattr(sub.user, 'ui_settings', None)
            if not settings_obj or not settings_obj.push_on:
                continue
            payload = json.dumps({
                'type': 'call_invite',
                'title': f'{label} از {sender_username}',
                'body': (
                    f'{sender_username} در گروه «{room.name}» تماس گرفته است'
                    if is_group else
                    f'{sender_username} در حال {label} با شما است'
                ),
                'room_id': room.id,
                'call_session_id': session_id,
                'call_kind': call_kind,
                'url': f'/rooms/{room.id}/?join_call={session_id}&call_kind={call_kind}',
            })
            try:
                from .webpush_min import send_push
                send_push(sub.endpoint, sub.keys, payload,
                          keys.private_pem, keys.public_key)
            except urllib.error.HTTPError as exc:
                if exc.code in (404, 410):
                    sub.delete()
            except Exception:
                pass
    except Exception:
        pass

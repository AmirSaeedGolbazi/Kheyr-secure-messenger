import time
import json
import hmac
import hashlib
import base64
import os
from asgiref.sync import async_to_sync
from channels.layers import get_channel_layer
from django.conf import settings
from django.http import JsonResponse
from django.contrib.auth.decorators import login_required
from django.shortcuts import get_object_or_404
from django.utils import timezone
from .models import Room, CallSession


def _notify_call_ws(room, room_event, user_payload=None, exclude_user_id=None):
    try:
        layer = get_channel_layer()
        if not layer:
            return
        async_to_sync(layer.group_send)(f'chat_{room.id}', room_event)
        if user_payload is not None:
            member_ids = room.members.values_list('id', flat=True)
            for uid in member_ids:
                if exclude_user_id is not None and uid == exclude_user_id:
                    continue
                async_to_sync(layer.group_send)(f'user_{uid}', {
                    'type': 'notify_event',
                    'payload': user_payload,
                })
    except Exception:
        pass


def _b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b'=').decode('ascii')


def _make_jwt(api_key, api_secret, identity, room_name, ttl_seconds=3600):
    header = {'alg': 'HS256', 'typ': 'JWT'}
    now = int(time.time())
    payload = {
        'exp': now + ttl_seconds, 'iss': api_key, 'nbf': now - 5,
        'sub': identity, 'name': identity,
        'video': {
            'room': room_name, 'roomJoin': True,
            'canPublish': True, 'canSubscribe': True, 'canPublishData': True,
        },
    }
    h = _b64url(json.dumps(header, separators=(',', ':')).encode())
    p = _b64url(json.dumps(payload, separators=(',', ':')).encode())
    sig = hmac.new(api_secret.encode(), f'{h}.{p}'.encode(), hashlib.sha256).digest()
    return f'{h}.{p}.{_b64url(sig)}'


@login_required
def create_call_session_api(request, room_id):
    if request.method != 'POST':
        return JsonResponse({'error': 'POST only'}, status=405)
    room = get_object_or_404(Room, id=room_id)
    if not room.members.filter(id=request.user.id).exists():
        return JsonResponse({'error': 'forbidden'}, status=403)
    try:
        body = json.loads(request.body)
    except Exception:
        return JsonResponse({'error': 'bad json'}, status=400)

    raw_keys = body.get('encrypted_keys', {})
    if not isinstance(raw_keys, dict) or not raw_keys:
        return JsonResponse({'error': 'missing'}, status=400)

    member_ids = set(str(uid) for uid in room.members.values_list('id', flat=True))
    encrypted_keys = {
        str(k): v for k, v in raw_keys.items()
        if str(k) in member_ids and isinstance(v, dict) and v.get('box') and v.get('nonce') and v.get('sender_pub')
    }
    if str(request.user.id) not in encrypted_keys:
        return JsonResponse({'error': 'initiator key missing'}, status=400)

    call_kind = CallSession.KIND_VIDEO if body.get('call_kind') == CallSession.KIND_VIDEO else CallSession.KIND_AUDIO

    old_session_ids = list(
        CallSession.objects.filter(room=room, is_active=True).values_list('id', flat=True)
    )
    if old_session_ids:
        CallSession.objects.filter(id__in=old_session_ids).update(
            is_active=False, ended_at=timezone.now()
        )
        for old_sid in old_session_ids:
            _notify_call_ws(
                room,
                {
                    'type': 'broadcast_call_ended',
                    'room_id': room.id,
                    'call_session_id': old_sid,
                },
                {
                    'type': 'call_ended',
                    'room_id': room.id,
                    'call_session_id': old_sid,
                },
            )

    session = CallSession.objects.create(
        room=room, initiator=request.user,
        encrypted_keys=encrypted_keys,
        call_kind=call_kind,
        is_active=True,
    )

    display_room_name = room.name if room.is_group else request.user.username
    _notify_call_ws(
        room,
        {
            'type': 'broadcast_call_invite',
            'from': request.user.id,
            'from_username': request.user.username,
            'room_id': room.id,
            'room_name': display_room_name,
            'call_session_id': session.id,
            'call_kind': call_kind,
        },
        {
            'type': 'call_invite',
            'room_id': room.id,
            'room_name': display_room_name,
            'is_group': bool(room.is_group),
            'from': request.user.id,
            'from_username': request.user.username,
            'call_session_id': session.id,
            'call_kind': call_kind,
        },
        exclude_user_id=request.user.id,
    )
    from .notifications import fire_call_invite_push
    fire_call_invite_push(room, request.user, session.id, call_kind)

    return JsonResponse({'call_session_id': session.id, 'call_kind': call_kind})


@login_required
def active_call_session_api(request, room_id):
    room = get_object_or_404(Room, id=room_id)
    if not room.members.filter(id=request.user.id).exists():
        return JsonResponse({'error': 'forbidden'}, status=403)
    session = CallSession.objects.filter(room=room, is_active=True).select_related('initiator').first()
    if not session:
        return JsonResponse({'active': False, 'session': None})
    has_key = str(request.user.id) in (session.encrypted_keys or {})
    return JsonResponse({
        'active': True,
        'session': {
            'id': session.id,
            'initiator_id': session.initiator_id,
            'initiator_username': session.initiator.username if session.initiator else '',
            'call_kind': session.call_kind or CallSession.KIND_AUDIO,
            'has_key': has_key,
            'created_at': session.created_at.isoformat(),
        },
    })


@login_required
def livekit_token_api(request, room_id, session_id):
    room = get_object_or_404(Room, id=room_id)
    if not room.members.filter(id=request.user.id).exists():
        return JsonResponse({'error': 'forbidden'}, status=403)
    session = get_object_or_404(CallSession, id=session_id, room=room, is_active=True)
    my_enc_key = session.encrypted_keys.get(str(request.user.id))
    if not my_enc_key:
        return JsonResponse({'error': 'no key for you'}, status=403)

    api_key = getattr(settings, 'LIVEKIT_API_KEY', '') or os.environ.get('LIVEKIT_API_KEY', '')
    api_secret = getattr(settings, 'LIVEKIT_API_SECRET', '') or os.environ.get('LIVEKIT_API_SECRET', '')
    lk_url = getattr(settings, 'LIVEKIT_URL', '') or os.environ.get('LIVEKIT_URL', 'ws://127.0.0.1:7880')

    if not api_key or not api_secret:
        return JsonResponse({'error': 'livekit_not_configured'}, status=503)

    livekit_room = f'room_{room.id}_call_{session.id}'
    token = _make_jwt(api_key, api_secret,
                      identity=f'user_{request.user.id}_{request.user.username}',
                      room_name=livekit_room)
    return JsonResponse({
        'token': token, 'url': lk_url, 'room': livekit_room,
        'call_session_id': session.id,
        'encrypted_aes_key_for_me': my_enc_key,
    })


@login_required
def end_call_session_api(request, room_id, session_id):
    if request.method != 'POST':
        return JsonResponse({'error': 'POST only'}, status=405)
    room = get_object_or_404(Room, id=room_id)
    if not room.members.filter(id=request.user.id).exists():
        return JsonResponse({'error': 'forbidden'}, status=403)
    session = get_object_or_404(CallSession, id=session_id, room=room)
    if room.is_group and session.initiator_id != request.user.id and not request.user.is_staff:
        return JsonResponse({'error': 'only initiator can end group call'}, status=403)
    session.is_active = False
    session.ended_at = timezone.now()
    session.save(update_fields=['is_active', 'ended_at'])
    _notify_call_ws(
        room,
        {
            'type': 'broadcast_call_ended',
            'room_id': room.id,
            'call_session_id': session.id,
        },
        {
            'type': 'call_ended',
            'room_id': room.id,
            'call_session_id': session.id,
        },
    )
    return JsonResponse({'ok': True})
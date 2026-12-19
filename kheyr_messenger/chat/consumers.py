import json
from channels.generic.websocket import AsyncWebsocketConsumer
from channels.db import database_sync_to_async
from .models import Room, Message, CallSession, WipeEpoch, MESSAGE_KINDS


class UserNotifyConsumer(AsyncWebsocketConsumer):
    """Real-time user-level notification stream for /rooms/ and other pages outside a specific chat room."""
    async def connect(self):
        self.user = self.scope['user']
        if not self.user or not self.user.is_authenticated:
            await self.close()
            return
        self.user_group = f'user_{self.user.id}'
        await self.channel_layer.group_add(self.user_group, self.channel_name)
        await self.accept()

    async def disconnect(self, code):
        if hasattr(self, 'user_group'):
            await self.channel_layer.group_discard(self.user_group, self.channel_name)

    async def notify_event(self, event):
        await self.send(text_data=json.dumps(event.get('payload') or {}))


class ChatConsumer(AsyncWebsocketConsumer):
    async def connect(self):
        self.user = self.scope['user']
        if not self.user.is_authenticated:
            await self.close(); return
        self.room_id = self.scope['url_route']['kwargs']['room_id']
        self.room = await self.get_room()
        if not self.room or not await self.is_member():
            await self.close(); return
        self.group_name = f'chat_{self.room_id}'
        await self.channel_layer.group_add(self.group_name, self.channel_name)
        await self.accept()

    async def disconnect(self, code):
        if hasattr(self, 'group_name'):
            await self.channel_layer.group_discard(self.group_name, self.channel_name)

    async def receive(self, text_data):
        if not await self.is_member():
            await self.close(); return
        try:
            data = json.loads(text_data)
        except Exception:
            return
        t = data.get('type')

        if t == 'chat_message':
            content = data.get('content')
            iv = data.get('iv')
            encrypted_keys = data.get('encrypted_keys', {})
            file_name = str(data.get('file_name', ''))[:255]
            kind = data.get('kind', 'text')
            if kind not in MESSAGE_KINDS:
                kind = 'text'
            if not content or not iv:
                return
            if not isinstance(encrypted_keys, dict) or not encrypted_keys:
                return
            parent_id = data.get('parent_id')
            msg = await self.save_message(content, iv, encrypted_keys, file_name, kind, parent_id)
            if msg is None:
                return
            payload = await self.serialize(msg)
            await self.channel_layer.group_send(self.group_name, {
                'type': 'broadcast', 'payload': payload,
            })
            await self._notify_room_members({
                'type': 'room_activity',
                'room_id': int(self.room_id),
                'sender_id': self.user.id,
                'message': payload,
            })
            from .notifications import fire_new_message_push
            fire_new_message_push(self.room, self.user)
            return

        if t == 'typing':
            await self.channel_layer.group_send(self.group_name, {
                'type': 'broadcast_typing',
                'from': self.user.id, 'from_username': self.user.username,
            })
            return

        if t == 'call_group_invite':
            session_id = data.get('call_session_id')
            call_info = await self.get_valid_call_session(session_id)
            if not call_info:
                return
            call_kind = call_info['call_kind'] or ('video' if data.get('call_kind') == 'video' else 'audio')
            display_room_name = call_info['room_name'] if call_info['is_group'] else self.user.username
            await self.channel_layer.group_send(self.group_name, {
                'type': 'broadcast_call_invite',
                'from': self.user.id,
                'from_username': self.user.username,
                'room_id': int(self.room_id),
                'room_name': display_room_name,
                'call_session_id': int(session_id),
                'call_kind': call_kind,
            })
            await self._notify_room_members({
                'type': 'call_invite',
                'room_id': int(self.room_id),
                'room_name': display_room_name,
                'is_group': call_info['is_group'],
                'from': self.user.id,
                'from_username': self.user.username,
                'call_session_id': int(session_id),
                'call_kind': call_kind,
            }, exclude_user_id=self.user.id)
            return

    async def _notify_room_members(self, evt_payload, exclude_user_id=None):
        member_ids = await self.get_member_ids()
        for uid in member_ids:
            if exclude_user_id is not None and uid == exclude_user_id:
                continue
            await self.channel_layer.group_send(f'user_{uid}', {
                'type': 'notify_event',
                'payload': evt_payload,
            })

    async def broadcast(self, event):
        payload = dict(event.get('payload') or {})
        payload['type'] = 'chat_message'
        await self.send(text_data=json.dumps(payload))

    async def broadcast_message_update(self, event):
        payload = dict(event.get('payload') or {})
        payload['type'] = 'message_update'
        payload['update_type'] = event.get('update_type')
        await self.send(text_data=json.dumps(payload))

    async def broadcast_typing(self, event):
        if event['from'] == self.user.id:
            return
        await self.send(text_data=json.dumps({
            'type': 'typing', 'from': event['from'], 'from_username': event['from_username'],
        }))

    async def broadcast_call_invite(self, event):
        await self.send(text_data=json.dumps({
            'type': 'call_group_invite',
            'from': event['from'],
            'from_username': event['from_username'],
            'room_id': event['room_id'],
            'room_name': event.get('room_name', ''),
            'call_session_id': event['call_session_id'],
            'call_kind': event.get('call_kind', 'audio'),
        }))

    async def broadcast_call_ended(self, event):
        await self.send(text_data=json.dumps({
            'type': 'call_ended',
            'room_id': event['room_id'],
            'call_session_id': event['call_session_id'],
        }))

    @database_sync_to_async
    def get_room(self):
        try:
            return Room.objects.get(id=self.room_id)
        except Room.DoesNotExist:
            return None

    @database_sync_to_async
    def is_member(self):
        return self.room.members.filter(id=self.user.id).exists()

    @database_sync_to_async
    def get_member_ids(self):
        return list(self.room.members.values_list('id', flat=True))

    @database_sync_to_async
    def get_valid_call_session(self, session_id):
        try:
            sid = int(session_id)
        except (TypeError, ValueError):
            return None
        cs = CallSession.objects.filter(
            id=sid, room_id=self.room.id, initiator=self.user, is_active=True
        ).select_related('room').first()
        if not cs:
            return None
        return {
            'room_name': cs.room.name,
            'is_group': bool(cs.room.is_group),
            'call_kind': cs.call_kind,
        }

    @database_sync_to_async
    def save_message(self, content, iv, encrypted_keys, file_name, kind, parent_id):
        member_ids = set(str(uid) for uid in self.room.members.values_list('id', flat=True))
        filtered_keys = {k: v for k, v in encrypted_keys.items() if str(k) in member_ids and isinstance(v, dict)}
        if not filtered_keys:
            return None
        parent = None
        if parent_id:
            parent = Message.objects.filter(id=parent_id, room_id=self.room.id).first()
        return Message.objects.create(
            room=self.room, sender=self.user,
            content=str(content)[:200000], iv=str(iv)[:128],
            encrypted_keys=filtered_keys, file_name=file_name,
            kind=kind, parent=parent,
            epoch=WipeEpoch.current().value,
        )

    @database_sync_to_async
    def serialize(self, msg):
        from .views import message_payload
        return message_payload(msg)
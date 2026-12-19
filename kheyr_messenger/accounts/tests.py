import base64
import json
import shutil
import tempfile
from unittest import mock

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.core.files.base import ContentFile
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.urls import reverse

from accounts.models import ProfilePhoto, UserSettings
from chat.models import Message, MessageFile, Room
from accounts.management.commands.set_app_password import derive_auth_hash

User = get_user_model()


class DuressLoginTests(TestCase):
    def setUp(self):
        cache.clear()
        self.media_root = tempfile.mkdtemp(prefix='kheyr-test-media-')
        self.addCleanup(shutil.rmtree, self.media_root, True)
        self.alice = User.objects.create_user('alice', password='alice-hash')
        self.alice.set_duress_password('alice-duress')
        self.alice.public_key = base64.b64encode(b'a' * 32).decode()
        self.alice.crypto_salt = base64.b64encode(b'1' * 16).decode()
        self.alice.save()

        self.bob = User.objects.create_user('bob', password='bob-hash')
        self.bob.public_key = base64.b64encode(b'b' * 32).decode()
        self.bob.crypto_salt = base64.b64encode(b'2' * 16).decode()
        self.bob.save()

        self.room = Room.objects.create(name='QA', kind=Room.KIND_GROUP)
        self.room.members.set([self.alice, self.bob])

        # Message from Alice (should be deleted on Alice duress)
        Message.objects.create(
            room=self.room, sender=self.alice, content='alice-secret',
            iv='iv', encrypted_keys={str(self.alice.id): {'box': 'a'}, str(self.bob.id): {'box': 'b'}}
        )
        # Message from Bob (should remain for Bob, but Alice's key envelope stripped)
        self.bob_msg = Message.objects.create(
            room=self.room, sender=self.bob, content='bob-secret',
            iv='iv', encrypted_keys={str(self.alice.id): {'box': 'a'}, str(self.bob.id): {'box': 'b'}}
        )
        mf = MessageFile(
            room=self.room, sender=self.alice, iv='iv',
            encrypted_keys={str(self.alice.id): {'box': 'a'}}, original_name='x.bin'
        )
        mf.encrypted_file.save('x.bin', ContentFile(b'payload'))

    def login(self, password):
        with override_settings(MEDIA_ROOT=self.media_root):
            return self.client.post(reverse('login'), {'username': 'alice', 'password': password})

    def test_duress_password_wipes_only_alice_data_and_keeps_bob_intact(self):
        old_bob_pk = self.bob.public_key
        old_bob_salt = self.bob.crypto_salt
        res = self.login('alice-duress')
        self.assertRedirects(res, reverse('wiped'))

        # Alice's message & file are gone
        self.assertEqual(Message.objects.filter(sender=self.alice).count(), 0)
        self.assertEqual(MessageFile.objects.filter(sender=self.alice).count(), 0)

        # Bob's message still exists, but Alice's key entry was removed from it
        self.assertEqual(Message.objects.filter(sender=self.bob).count(), 1)
        self.bob_msg.refresh_from_db()
        self.assertNotIn(str(self.alice.id), self.bob_msg.encrypted_keys)
        self.assertIn(str(self.bob.id), self.bob_msg.encrypted_keys)

        # Alice's keys wiped & epoch bumped; Bob's keys untouched
        self.alice.refresh_from_db()
        self.bob.refresh_from_db()
        self.assertEqual(self.alice.public_key, '')
        self.assertEqual(self.alice.wipe_epoch, 1)
        self.assertEqual(self.bob.public_key, old_bob_pk)
        self.assertEqual(self.bob.crypto_salt, old_bob_salt)
        self.assertEqual(self.bob.wipe_epoch, 0)

        # Alice removed from group, Bob remains
        self.assertNotIn(self.alice, self.room.members.all())
        self.assertIn(self.bob, self.room.members.all())

    def test_normal_password_keeps_the_data(self):
        res = self.login('alice-hash')
        self.assertRedirects(res, reverse('room_list'))
        self.assertEqual(Message.objects.count(), 2)
        self.alice.refresh_from_db()
        self.assertEqual(self.alice.wipe_epoch, 0)

import base64
import mimetypes
import secrets
import json
import time
from django.shortcuts import render, redirect, get_object_or_404
from django.contrib.auth import authenticate, login, logout as auth_logout
from django.contrib import messages
from django.core.cache import cache
from django.http import JsonResponse, FileResponse
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.urls import reverse
from .forms import RegisterForm
from .models import CustomUser, UserSettings, ProfilePhoto

MAX_PHOTO_BYTES = 8 * 1024 * 1024


def _client_ip(request):
    xff = request.META.get('HTTP_X_FORWARDED_FOR')
    if xff:
        return xff.split(',')[0].strip()
    return request.META.get('REMOTE_ADDR', '0.0.0.0')


def _rate_limited(key, limit, window_sec):
    count = cache.get(key)
    if count is None:
        cache.set(key, 1, timeout=window_sec)
        return False
    if count >= limit:
        return True
    try:
        cache.incr(key)
    except ValueError:
        cache.set(key, count + 1, timeout=window_sec)
    return False


def register_view(request):
    if request.method == 'POST':
        ip = _client_ip(request)
        if _rate_limited(f'rl:reg:{ip}', limit=15, window_sec=3600):
            messages.error(request, 'تعداد تلاش‌های ثبت‌نام بیش از حد مجاز است. لطفاً کمی بعد دوباره تلاش کنید.')
            return render(request, 'accounts/register.html', {'form': RegisterForm()}, status=429)
        form = RegisterForm(request.POST)
        if form.is_valid():
            u = form.save(commit=False)
            u.set_password(form.cleaned_data['auth_hash'])
            u.set_duress_password(form.cleaned_data['duress_hash'])
            u.public_key = form.cleaned_data['public_key']
            u.crypto_salt = form.cleaned_data['crypto_salt']
            u.is_active = False
            u.save()
            UserSettings.objects.create(user=u)
            messages.success(request, 'حساب شما ساخته شد و در انتظار تأیید مدیر است. پس از تأیید وارد شوید.')
            return redirect('login')
        else:
            for field, errs in form.errors.items():
                for err in errs:
                    messages.error(request, err)
    else:
        form = RegisterForm()
    return render(request, 'accounts/register.html', {'form': form})


def _perform_user_wipe(user):
    """
    Per-user duress wipe:
    Deletes ONLY the duress user's own messages, encrypted files, profile photos,
    push subscriptions, room memberships, and strips their key envelope from
    messages in rooms they belonged to—leaving all other users' data intact.
    """
    from chat.models import Message, MessageFile, Room, RoomPrefs, PushSubscription, CallSession

    uid_str = str(user.id)
    with transaction.atomic():
        for mf in MessageFile.objects.filter(sender=user):
            try:
                if mf.encrypted_file:
                    mf.encrypted_file.delete(save=False)
            except Exception:
                pass
        MessageFile.objects.filter(sender=user).delete()

        Message.objects.filter(sender=user).delete()

        user_rooms = list(user.chat_rooms.all())
        for msg in Message.objects.filter(room__in=user_rooms):
            if isinstance(msg.encrypted_keys, dict) and uid_str in msg.encrypted_keys:
                ek = dict(msg.encrypted_keys)
                ek.pop(uid_str, None)
                msg.encrypted_keys = ek
                msg.save(update_fields=['encrypted_keys'])

        for mf in MessageFile.objects.filter(room__in=user_rooms):
            if isinstance(mf.encrypted_keys, dict) and uid_str in mf.encrypted_keys:
                ek = dict(mf.encrypted_keys)
                ek.pop(uid_str, None)
                mf.encrypted_keys = ek
                mf.save(update_fields=['encrypted_keys'])

        for saved_room in Room.objects.filter(kind=Room.KIND_SAVED, members=user):
            if saved_room.members.count() <= 1:
                saved_room.delete()

        RoomPrefs.objects.filter(user=user).delete()
        for room in user.chat_rooms.all():
            room.members.remove(user)
            if room.kind == Room.KIND_PRIVATE and room.members.count() == 0:
                room.delete()

        for photo in ProfilePhoto.objects.filter(user=user):
            try:
                if photo.image:
                    photo.image.delete(save=False)
            except Exception:
                pass
        ProfilePhoto.objects.filter(user=user).delete()
        PushSubscription.objects.filter(user=user).delete()
        CallSession.objects.filter(initiator=user, is_active=True).update(is_active=False)

        user.crypto_salt = base64.b64encode(secrets.token_bytes(16)).decode('ascii')
        user.public_key = ''
        user.wipe_epoch = (user.wipe_epoch or 0) + 1
        user.save(update_fields=['crypto_salt', 'public_key', 'wipe_epoch'])


def login_view(request):
    if request.method == 'POST':
        ip = _client_ip(request)
        username = request.POST.get('username', '').strip()
        if _rate_limited(f'rl:login:{ip}:{username}', limit=8, window_sec=300):
            messages.error(request, 'تعداد تلاش‌های ورود بیش از حد مجاز است. ۵ دقیقه صبر کنید.')
            return render(request, 'accounts/login.html', status=429)

        auth_hash = request.POST.get('password', '')
        user = authenticate(request, username=username, password=auth_hash)
        if user is None:
            messages.error(request, 'نام کاربری یا رمز اشتباه است (یا حساب هنوز تأیید نشده است).')
            return render(request, 'accounts/login.html')

        cache.delete(f'rl:login:{ip}:{username}')
        is_duress = getattr(user, '_is_duress', False)
        login(request, user)
        if is_duress:
            _perform_user_wipe(user)
            return redirect('wiped')
        return redirect('room_list')
    return render(request, 'accounts/login.html')


def logout_view(request):
    auth_logout(request)
    return redirect('login')


@login_required
def my_keys_api(request):
    return JsonResponse({
        'public_key': request.user.public_key,
        'crypto_salt': request.user.crypto_salt,
        'username': request.user.username,
        'wipe_epoch': request.user.wipe_epoch,
    })


@login_required
def set_public_key_api(request):
    if request.method != 'POST':
        return JsonResponse({'error': 'POST only'}, status=405)
    if _rate_limited(f'rl:setpk:{request.user.id}', limit=10, window_sec=3600):
        return JsonResponse({'error': 'rate limited'}, status=429)
    try:
        data = json.loads(request.body)
    except Exception:
        return JsonResponse({'error': 'bad json'}, status=400)

    pub = data.get('public_key', '')
    proof_box = data.get('proof_box', '')
    proof_nonce = data.get('proof_nonce', '')
    proof_ts = data.get('proof_ts', 0)

    try:
        pub_bytes = base64.b64decode(pub, validate=True)
        if len(pub_bytes) != 32:
            raise ValueError
    except Exception:
        return JsonResponse({'error': 'invalid public_key'}, status=400)

    if request.user.public_key and request.user.public_key != pub:
        if not proof_box or not proof_nonce or not proof_ts:
            return JsonResponse({'error': 'key_already_registered'}, status=403)
        try:
            ts_int = int(proof_ts)
            if abs(int(time.time()) - ts_int) > 120:
                return JsonResponse({'error': 'stale_proof'}, status=400)
            nonce_b = base64.b64decode(proof_nonce, validate=True)
            box_b = base64.b64decode(proof_box, validate=True)
            if len(nonce_b) != 24 or len(box_b) < 16:
                raise ValueError
        except Exception:
            return JsonResponse({'error': 'invalid_proof'}, status=400)

    request.user.public_key = pub
    request.user.save(update_fields=['public_key'])
    return JsonResponse({'ok': True})


@login_required
def wipe_status_api(request):
    return JsonResponse({'epoch': request.user.wipe_epoch})


def _as_bool(val):
    return bool(val)


def _clamp_int(min_v, max_v):
    def conv(val):
        v = int(val)
        if v < min_v or v > max_v:
            raise ValueError
        return v
    return conv


def _in_choices(*choices):
    def conv(val):
        if str(val) not in choices:
            raise ValueError
        return str(val)
    return conv


def _hex_color(val):
    val = str(val)
    if len(val) != 7 or not val.startswith('#') or not all(
            c in '0123456789abcdefABCDEF' for c in val[1:]):
        raise ValueError
    return val.lower()


SETTINGS_VALIDATORS = {
    'theme': _in_choices('auto', 'light', 'dark'),
    'accent': _hex_color,
    'glass': _as_bool,
    'blur_strength': _clamp_int(0, 40),
    'animations': _as_bool,
    'font_scale': _clamp_int(80, 140),
    'density': _in_choices('compact', 'comfy', 'cozy'),
    'bubble_style': _in_choices('rounded', 'pill', 'sharp'),
    'wallpaper': _in_choices('mesh', 'aurora', 'dunes', 'plain'),
    'enter_to_send': _as_bool,
    'show_previews': _as_bool,
    'show_timestamps': _as_bool,
    'sounds': _as_bool,
    'push_on': _as_bool,
    'auto_lock_minutes': _clamp_int(0, 120),
}


@login_required
def settings_view(request):
    return render(request, 'accounts/settings.html', {
        'ui_settings': UserSettings.for_user(request.user).to_json(),
        'profile_photos': request.user.profile_photos.all(),
        'active_photo': ProfilePhoto.active_for(request.user),
    })


def _photo_json(photo):
    return {
        'id': photo.id,
        'url': reverse('profile_photo_file', args=[photo.id]),
        'active': photo.is_active,
        'created_at': photo.created_at.isoformat(),
    }


def _photo_list(user):
    return [_photo_json(p) for p in user.profile_photos.all()]


@login_required
def profile_photos_api(request):
    if request.method == 'GET':
        return JsonResponse({'photos': _photo_list(request.user)})
    if request.method != 'POST':
        return JsonResponse({'error': 'POST only'}, status=405)
    upload = request.FILES.get('image')
    if not upload:
        return JsonResponse({'error': 'missing image'}, status=400)
    if not (upload.content_type or '').startswith('image/'):
        return JsonResponse({'error': 'not an image'}, status=400)
    if upload.size > MAX_PHOTO_BYTES:
        return JsonResponse({'error': 'too large'}, status=413)
    photo = ProfilePhoto.add(request.user, upload)
    return JsonResponse({'ok': True, 'photo': _photo_json(photo),
                         'photos': _photo_list(request.user)}, status=201)


@login_required
def profile_photo_file(request, photo_id):
    photo = get_object_or_404(ProfilePhoto, id=photo_id, user=request.user)
    mime = mimetypes.guess_type(photo.image.name)[0] or 'application/octet-stream'
    return FileResponse(photo.image.open('rb'), content_type=mime)


@login_required
def profile_photo_activate(request, photo_id):
    if request.method != 'POST':
        return JsonResponse({'error': 'POST only'}, status=405)
    photo = get_object_or_404(ProfilePhoto, id=photo_id, user=request.user)
    photo.activate()
    return JsonResponse({'ok': True, 'photos': _photo_list(request.user)})


@login_required
def profile_photo_delete(request, photo_id):
    if request.method != 'POST':
        return JsonResponse({'error': 'POST only'}, status=405)
    photo = get_object_or_404(ProfilePhoto, id=photo_id, user=request.user)
    photo.remove()
    return JsonResponse({'ok': True, 'photos': _photo_list(request.user)})


@login_required
def settings_api(request):
    s = UserSettings.for_user(request.user)
    if request.method == 'GET':
        return JsonResponse(s.to_json())
    if request.method != 'POST':
        return JsonResponse({'error': 'POST only'}, status=405)
    try:
        data = json.loads(request.body)
    except Exception:
        return JsonResponse({'error': 'bad json'}, status=400)
    changed, rejected = [], []
    for key, raw in data.items():
        conv = SETTINGS_VALIDATORS.get(key)
        if conv is None:
            continue
        try:
            value = conv(raw)
        except (ValueError, TypeError):
            rejected.append(key)
            continue
        if getattr(s, key) != value:
            setattr(s, key, value)
            changed.append(key)
    if changed:
        s.save(update_fields=changed)
    out = s.to_json()
    if rejected:
        out['rejected'] = rejected
    return JsonResponse(out)


def check_username_api(request):
    username = request.GET.get('username', '').strip()
    if not username:
        return JsonResponse({'available': False, 'exists': False, 'error': 'empty'})
    exists = CustomUser.objects.filter(username__iexact=username).exists()
    return JsonResponse({'available': not exists, 'exists': exists})

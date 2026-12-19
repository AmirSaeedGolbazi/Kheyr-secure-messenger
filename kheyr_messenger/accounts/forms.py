import base64
import re
from django import forms
from .models import CustomUser

HEX64_RE = re.compile(r'^[0-9a-fA-F]{64}$')
USERNAME_RE = re.compile(r'^[a-zA-Z0-9_]{3,32}$')


class RegisterForm(forms.ModelForm):
    password = forms.CharField(widget=forms.HiddenInput, required=False)
    duress_password = forms.CharField(widget=forms.HiddenInput, required=False)
    auth_hash = forms.CharField(widget=forms.HiddenInput, required=False)
    duress_hash = forms.CharField(widget=forms.HiddenInput, required=False)
    public_key = forms.CharField(widget=forms.HiddenInput, required=False)
    crypto_salt = forms.CharField(widget=forms.HiddenInput, required=False)

    class Meta:
        model = CustomUser
        fields = ('username',)
        labels = {'username': 'نام کاربری'}

    def clean_username(self):
        username = self.cleaned_data.get('username', '').strip()
        if not USERNAME_RE.match(username):
            raise forms.ValidationError("نام کاربری باید ۳ تا ۳۲ کاراکتر و شامل حروف انگلیسی، عدد یا _ باشد.")
        if CustomUser.objects.filter(username__iexact=username).exists():
            raise forms.ValidationError("این نام کاربری قبلاً گرفته شده است.")
        return username

    def clean(self):
        data = super().clean()
        auth_hash = data.get('auth_hash', '')
        duress_hash = data.get('duress_hash', '')
        pub = data.get('public_key', '')
        salt = data.get('crypto_salt', '')

        if not HEX64_RE.match(auth_hash):
            raise forms.ValidationError("خطای امنیتی: هش رمز معتبر نیست.")
        if not HEX64_RE.match(duress_hash):
            raise forms.ValidationError("خطای امنیتی: هش رمز دوم معتبر نیست.")
        if auth_hash == duress_hash:
            raise forms.ValidationError("رمز اصلی و رمز اضطراری نباید یکسان باشند.")
        try:
            if len(base64.b64decode(pub, validate=True)) != 32:
                raise ValueError
        except Exception:
            raise forms.ValidationError("خطای امنیتی: کلید عمومی معتبر نیست.")
        try:
            if len(base64.b64decode(salt, validate=True)) < 16:
                raise ValueError
        except Exception:
            raise forms.ValidationError("خطای امنیتی: salt معتبر نیست.")
        return data

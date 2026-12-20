from allauth.account.adapter import DefaultAccountAdapter
from allauth.socialaccount.adapter import DefaultSocialAccountAdapter
from django.contrib.auth.password_validation import CommonPasswordValidator, MinimumLengthValidator
from django.core.exceptions import ValidationError

from .models import UserProfile


class AccountAdapter(DefaultAccountAdapter):
    def clean_password(self, password, user=None):
        if getattr(getattr(self.request, "resolver_match", None), "url_name", None) != "account_signup":
            return super().clean_password(password, user)
        MinimumLengthValidator(8).validate(password)
        if user and password.casefold() in {user.username.casefold(), user.email.casefold()}:
            raise ValidationError("請勿直接使用帳號或電子信箱當密碼。")
        try:
            CommonPasswordValidator().validate(password)
        except ValidationError:
            raise ValidationError("這組密碼太常見，請改用幾個不相關的詞組合。", code="password_too_common")
        return password


class SocialAccountAdapter(DefaultSocialAccountAdapter):
    def save_user(self, request, sociallogin, form=None):
        user = super().save_user(request, sociallogin, form)
        if form is None:
            # Automatic signup skips ProfileSignupForm.
            UserProfile.objects.get_or_create(
                user=user,
                defaults={"display_name": (user.get_full_name() or user.username)[:50]},
            )
        return user

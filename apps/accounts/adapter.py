from urllib.parse import urlsplit, urlunsplit

from allauth.account.adapter import DefaultAccountAdapter
from allauth.account.models import EmailAddress
from allauth.socialaccount.adapter import DefaultSocialAccountAdapter
from django.conf import settings
from django.contrib.auth.password_validation import CommonPasswordValidator, MinimumLengthValidator
from django.core.exceptions import ValidationError

from .models import UserProfile


class AccountAdapter(DefaultAccountAdapter):
    def render_mail(self, template_prefix, email, context, headers=None):
        context = dict(context)
        origin = urlsplit(settings.ACCOUNT_EMAIL_ORIGIN)
        for field in ("password_reset_url", "activate_url", "signup_url"):
            if context.get(field):
                link = urlsplit(context[field])
                context[field] = urlunsplit((
                    origin.scheme, origin.netloc, link.path, link.query, link.fragment,
                ))
        return super().render_mail(template_prefix, email, context, headers=headers)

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
    def authenticate_by_email(self, sociallogin):
        if sociallogin.account.provider != "google":
            return super().authenticate_by_email(sociallogin)

        # The provider has already checked Google's verified-email claim.
        for address in sociallogin.email_addresses:
            if not address.verified or not self.can_authenticate_by_email(sociallogin, address.email):
                continue
            matches = list(EmailAddress.objects.filter(
                email__iexact=address.email, verified=True, user__is_active=True,
            ).select_related("user")[:2])
            if len(matches) == 1:
                return matches[0].user, address.email
        return None

    def save_user(self, request, sociallogin, form=None):
        user = super().save_user(request, sociallogin, form)
        if form is None:
            # Automatic signup skips ProfileSignupForm.
            UserProfile.objects.get_or_create(
                user=user,
                defaults={"display_name": (user.get_full_name() or user.username)[:50]},
            )
        return user

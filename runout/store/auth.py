"""Login throttling: too many failures for one email from one IP blocks more tries."""

from datetime import timedelta

from django.conf import settings
from django.contrib.auth.backends import ModelBackend
from django.contrib.auth.signals import user_logged_in, user_login_failed
from django.core.exceptions import PermissionDenied
from django.dispatch import receiver
from django.utils import timezone

from .models import FailedLogin


def client_ip(request):
    # Caddy replaces X-Forwarded-For with the address it saw. The last entry is the
    # one added by our own proxy; earlier entries could be forged by the client.
    # Revisit this when a load balancer or CloudFront is placed in front.
    forwarded = request.META.get("HTTP_X_FORWARDED_FOR")
    if forwarded and not settings.DEBUG:
        return forwarded.split(",")[-1].strip()
    return request.META.get("REMOTE_ADDR") or "127.0.0.1"


def _email(value):
    return (value or "").strip().lower()[:254]


class ThrottledBackend(ModelBackend):
    """Applies to the store login and the admin login alike."""

    def authenticate(self, request, username=None, password=None, **kwargs):
        if request is not None:
            since = timezone.now() - timedelta(minutes=settings.LOGIN_FAILURE_WINDOW_MINUTES)
            failures = FailedLogin.objects.filter(
                email=_email(username), ip=client_ip(request), at__gte=since
            ).count()
            if failures >= settings.LOGIN_FAILURE_LIMIT:
                raise PermissionDenied  # stops here without checking the password
        return super().authenticate(request, username=username, password=password, **kwargs)


@receiver(user_login_failed)
def record_failure(sender, credentials, request=None, **kwargs):
    if request is None:
        return
    FailedLogin.objects.filter(at__lt=timezone.now() - timedelta(days=1)).delete()
    FailedLogin.objects.create(email=_email(credentials.get("username")), ip=client_ip(request))


@receiver(user_logged_in)
def clear_failures(sender, request, user, **kwargs):
    FailedLogin.objects.filter(email=user.email, ip=client_ip(request)).delete()

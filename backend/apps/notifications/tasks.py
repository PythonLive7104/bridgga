"""Email for a notification."""

from __future__ import annotations

import structlog
from celery import shared_task
from django.conf import settings
from django.core.mail import send_mail
from django.utils import timezone

from apps.common.tenancy import unscoped

logger = structlog.get_logger(__name__)


@shared_task(name="apps.notifications.tasks.send_notification_email")
def send_notification_email(notification_id: int) -> bool:
    """Send once. A retry after a crash must not send a second copy."""
    from apps.notifications.models import Notification

    with unscoped():
        row = Notification.all_objects.select_related("user").filter(pk=notification_id).first()
        if row is None or row.emailed_at is not None or not row.user.email:
            return False

        from django.utils.translation import gettext as _
        from django.utils.translation import override

        from apps.notifications.messages import for_row

        # In the recipient's language, not whoever's request or worker this is.
        language = getattr(row.user, "locale", "") or "en"
        with override(language):
            title, body = for_row(row)
            footer = _("You can change which of these you get under Settings > Notifications.")
        url = settings.FRONTEND_URL.rstrip("/") + (row.link or "/notifications")
        text = f"{body}\n\n{url}\n\n" if body else f"{url}\n\n"
        text += footer
        send_mail(title, text, None, [row.user.email], fail_silently=False)

        # Stamped after the send: if the send raised, the next attempt tries
        # again. The opposite order loses the email on a transient failure.
        row.emailed_at = timezone.now()
        row.save(update_fields=["emailed_at", "updated_at"])
    logger.info("notification_emailed", kind=row.kind)
    return True

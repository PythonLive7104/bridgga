"""Sending over SMTP (PRD section 39).

Covers more than it looks like it does. Resend, SendGrid, Mailgun, Postmark
and SES all speak SMTP with an API key as the password, so one implementation
serves five of the seven providers section 39 names -- and the sixth and
seventh, Gmail and Microsoft, also work this way for a customer using an app
password rather than OAuth.

**``smtplib`` directly rather than Django's mail backend.** Django's backend
reads credentials from settings, and these are per-mailbox and per-tenant:
one organization's Resend key and another's Gmail app password have to be in
flight at the same time. Using the backend would mean mutating settings per
send, which is a race in any worker that handles two tenants.

**Failures are classified, not re-raised.** A refused password and an
unreachable host call for opposite responses -- stop and tell the customer,
or try again later -- and a caller cannot tell them apart from an
``SMTPException``.
"""

from __future__ import annotations

import smtplib
import ssl
import uuid
from email.message import EmailMessage as PyEmailMessage
from email.utils import formataddr, formatdate, make_msgid
from typing import Any

import structlog

from apps.messaging.models import OAUTH_PROVIDERS
from apps.messaging.providers.base import (
    EmailProvider,
    MailboxAuthError,
    MailboxError,
    MailboxUnavailable,
)

logger = structlog.get_logger(__name__)

#: Seconds. Long enough for a slow handshake, short enough that a worker
#: holding a dead connection is noticed within a send cycle.
SMTP_TIMEOUT = 20.0


class SmtpProvider(EmailProvider):
    name = "smtp"

    def _connect(self, mailbox: Any) -> smtplib.SMTP:
        oauth_app = None
        if mailbox.provider in OAUTH_PROVIDERS:
            from apps.messaging import oauth

            oauth_app = oauth.app_for(mailbox.provider)
            host, port = oauth_app.smtp
        else:
            host, port = mailbox.host, mailbox.port
        if not host:
            raise MailboxError("No SMTP host configured for this mailbox.")

        try:
            if port == 465:
                # Implicit TLS. Separate class rather than STARTTLS: port 465
                # expects the handshake before any SMTP command.
                connection: smtplib.SMTP = smtplib.SMTP_SSL(
                    host, port, timeout=SMTP_TIMEOUT, context=ssl.create_default_context()
                )
            else:
                connection = smtplib.SMTP(host, port, timeout=SMTP_TIMEOUT)
                if mailbox.use_tls or oauth_app is not None:
                    connection.starttls(context=ssl.create_default_context())
        except (OSError, smtplib.SMTPException) as exc:
            raise MailboxUnavailable(f"Could not reach {host}:{port} -- {exc}") from exc

        if oauth_app is not None:
            return self._login_oauth(connection, mailbox)

        secret = mailbox.get_secret()
        if mailbox.username and secret:
            try:
                connection.login(mailbox.username, secret)
            except smtplib.SMTPAuthenticationError as exc:
                connection.close()
                # The one failure a customer can act on, so it says so
                # plainly and does not leak the credential into the message.
                raise MailboxAuthError(
                    "The server rejected the username or password for this mailbox."
                ) from exc
            except smtplib.SMTPException as exc:
                connection.close()
                raise MailboxUnavailable(f"The server refused the login attempt: {exc}") from exc

        return connection

    @staticmethod
    def _login_oauth(connection: smtplib.SMTP, mailbox: Any) -> smtplib.SMTP:
        """Authenticate with XOAUTH2, retrying once on a stale cached token."""
        from apps.messaging import oauth

        for attempt in (1, 2):
            token = oauth.access_token(mailbox)
            code, _ = connection.docmd(
                "AUTH", "XOAUTH2 " + oauth.xoauth2_b64(mailbox.email_address, token)
            )
            if code == 235:
                return connection
            if code == 334:
                # The server sends a JSON error and wants an empty line back.
                connection.docmd("")
            oauth.forget_token(mailbox)
            if attempt == 2:
                connection.close()
                raise MailboxAuthError(
                    "The provider rejected this mailbox's sign-in. Reconnect it."
                )
        raise AssertionError("unreachable")  # pragma: no cover

    def verify(self, mailbox: Any) -> None:
        """Open a connection and authenticate, then hang up without sending.

        Checked before a mailbox is marked connected, because the alternative
        is discovering a typo at the moment a campaign launches.
        """
        connection = self._connect(mailbox)
        try:
            connection.noop()
        finally:
            try:
                connection.quit()
            except smtplib.SMTPException:
                connection.close()

    def send(
        self,
        *,
        mailbox: Any,
        to: str,
        subject: str,
        text: str,
        html: str = "",
        headers: dict[str, str] | None = None,
    ) -> str:
        message = PyEmailMessage()
        message["From"] = (
            formataddr((mailbox.display_name, mailbox.email_address))
            if mailbox.display_name
            else mailbox.email_address
        )
        message["To"] = to
        message["Subject"] = subject
        message["Date"] = formatdate(localtime=True)
        message["Message-ID"] = make_msgid(domain=mailbox.domain or None)
        if mailbox.reply_to:
            message["Reply-To"] = mailbox.reply_to

        for key, value in (headers or {}).items():
            if not value:
                continue
            # Replace, not append. ``message[key] = value`` on an
            # ``EmailMessage`` *adds* a header, so a caller supplying
            # ``Message-ID`` -- which 3.8 does, so a reply can be threaded
            # back to the message it answers -- would produce two of them.
            # Two Message-ID headers is malformed and some receiving servers
            # reject it outright.
            del message[key]
            message[key] = value

        message.set_content(text)
        if html:
            message.add_alternative(html, subtype="html")

        connection = self._connect(mailbox)
        try:
            connection.send_message(message)
        except smtplib.SMTPRecipientsRefused as exc:
            # The address itself was refused. Not retryable, and worth
            # recording against the contact as a hard bounce.
            raise MailboxError(f"The server refused the recipient: {exc}") from exc
        except smtplib.SMTPException as exc:
            raise MailboxUnavailable(f"The server refused the message: {exc}") from exc
        finally:
            try:
                connection.quit()
            except smtplib.SMTPException:
                connection.close()

        return str(message["Message-ID"] or uuid.uuid4())


__all__ = ["SMTP_TIMEOUT", "SmtpProvider"]

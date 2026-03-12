"""Minimal SMTP mailer (optional).

If SMTP config is missing, we *do not* raise. Instead we return (False, reason)
so the app can show a dev-friendly message.

Env vars (.env):
- SMTP_HOST
- SMTP_PORT (default 587)
- SMTP_USER
- SMTP_PASS
- SMTP_FROM (default SMTP_USER)
- SMTP_TLS (default 1)

In dev without SMTP, we print the mail to the console.
"""

from __future__ import annotations

import os
import smtplib
from email.message import EmailMessage


def send_email(to_email: str, subject: str, body: str) -> tuple[bool, str]:
    to_email = (to_email or '').strip()
    subject = (subject or '').strip()
    body = (body or '').strip()

    host = (os.getenv('SMTP_HOST') or '').strip()
    user = (os.getenv('SMTP_USER') or '').strip()
    passwd = (os.getenv('SMTP_PASS') or '').strip()
    sender = (os.getenv('SMTP_FROM') or user or 'no-reply@localhost').strip()
    port = int(os.getenv('SMTP_PORT') or '587')
    use_tls = (os.getenv('SMTP_TLS') or '1').strip().lower() in ('1','true','yes','on')

    # Dev fallback
    if not host or not user or not passwd:
        try:
            print('--- SMTP not configured. Email would be: ---')
            print('To:', to_email)
            print('Subject:', subject)
            print(body)
            print('--- end ---')
        except Exception:
            pass
        return False, 'smtp_not_configured'

    try:
        msg = EmailMessage()
        msg['Subject'] = subject
        msg['From'] = sender
        msg['To'] = to_email
        msg.set_content(body)

        with smtplib.SMTP(host, port, timeout=15) as s:
            if use_tls:
                s.starttls()
            s.login(user, passwd)
            s.send_message(msg)
        return True, 'sent'
    except Exception as e:
        return False, str(e)

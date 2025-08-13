from __future__ import annotations

from email.message import EmailMessage
import aiosmtplib
from jinja2 import Environment, FileSystemLoader, select_autoescape
from app.core.config import settings

_env = Environment(
    loader=FileSystemLoader("app/templates"),
    autoescape=select_autoescape(["html", "xml"]),
)


async def send_email(to: str, subject: str, template_name: str, context: dict) -> None:
    template = _env.get_template(template_name)
    html_body = template.render(**context)

    msg = EmailMessage()
    msg["From"] = settings.MAIL_FROM
    msg["To"] = to
    msg["Subject"] = subject
    msg.set_content("Please use an HTML-capable email client.")
    msg.add_alternative(html_body, subtype="html")

    await aiosmtplib.send(
        msg,
        hostname=settings.SMTP_HOST,
        port=settings.SMTP_PORT,
    )


async def send_verification_email(to: str, verify_link: str) -> None:
    await send_email(
        to=to,
        subject="Verify your email",
        template_name="verify_email.html",
        context={"verify_link": verify_link},
    )


async def send_password_reset_email(to: str, reset_link: str) -> None:
    await send_email(
        to=to,
        subject="Reset your password",
        template_name="password_reset.html",
        context={"reset_link": reset_link},
    )

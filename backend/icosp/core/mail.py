import os
import smtplib
from email.message import EmailMessage
from urllib.parse import urlencode


def _send_link(email: str, token: str, page: str, subject: str, action: str) -> None:
    """Fragments are consumed by Vue and stay out of HTTP access logs."""
    origin = os.environ["ICOSP_PUBLIC_ORIGIN"].rstrip("/")
    link = f"{origin}{page}?{urlencode({'token': token})}"
    message = EmailMessage()
    message["From"] = os.environ["ICOSP_MAIL_FROM"]
    message["To"] = email
    message["Subject"] = subject
    message.set_content(f"请打开下面的链接{action}。链接在 15 分钟内有效，只能使用一次。\n\n{link}\n")
    with smtplib.SMTP(os.environ["ICOSP_SMTP_HOST"], int(os.environ["ICOSP_SMTP_PORT"]), timeout=5) as smtp:
        smtp.send_message(message)


def send_registration_email(email: str, token: str) -> None:
    _send_link(email, token, "/#register", "验证邮箱，创建 ICOSP 账号", "设置账号和密码")


def send_password_reset_email(email: str, token: str) -> None:
    _send_link(email, token, "/reset-password#reset", "重置 ICOSP 账号密码", "设置新密码")

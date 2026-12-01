import os
import smtplib
from email.message import EmailMessage
from urllib.parse import urlencode


def send_registration_email(email: str, token: str) -> None:
    """The link fragment is consumed by Vue and stays out of HTTP access logs."""
    origin = os.environ["ICOSP_PUBLIC_ORIGIN"].rstrip("/")
    link = f"{origin}/#register?{urlencode({'token': token})}"
    message = EmailMessage()
    message["From"] = os.environ["ICOSP_MAIL_FROM"]
    message["To"] = email
    message["Subject"] = "验证邮箱，创建 ICOSP 账号"
    message.set_content(f"请打开下面的链接设置账号和密码。链接在 15 分钟内有效，只能使用一次。\n\n{link}\n")
    with smtplib.SMTP(os.environ["ICOSP_SMTP_HOST"], int(os.environ["ICOSP_SMTP_PORT"]), timeout=5) as smtp:
        smtp.send_message(message)

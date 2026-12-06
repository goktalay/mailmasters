"""Giden posta: iletiyi oluşturur ve SMTP ile gönderir."""
import base64
import smtplib
import socket
import ssl
from email.message import EmailMessage
from email.utils import formataddr, formatdate, make_msgid

from . import config, security
from .mailparse import html_to_text


class SmtpError(Exception):
    def __init__(self, code, detail=''):
        super().__init__(code)
        self.code, self.detail = code, detail


class _Plain(smtplib.SMTP):
    ip = None

    def _get_socket(self, host, port, timeout):
        return socket.create_connection((self.ip, port), timeout)


class _Tls(smtplib.SMTP_SSL):
    ip = None

    def _get_socket(self, host, port, timeout):
        sock = socket.create_connection((self.ip, port), timeout)
        return self.context.wrap_socket(sock, server_hostname=host)


def _open(acc, password):
    try:
        ip = security.vet_host(acc['smtp_host'], acc['smtp_port'], security.SMTP_PORTS)
    except security.HostError as e:
        raise SmtpError(str(e))
    try:
        if acc['smtp_sec'] == 'ssl':
            s = _Tls(timeout=config.NET_TIMEOUT_S, context=ssl.create_default_context())
        else:
            s = _Plain(timeout=config.NET_TIMEOUT_S)
        s.ip = ip
        s._host = acc['smtp_host']   # STARTTLS sertifika denetimi bu adı kullanır (connect() ile bağlanınca smtplib kendisi atamaz)
        s.connect(acc['smtp_host'], int(acc['smtp_port']))
        s.ehlo()
        if acc['smtp_sec'] == 'starttls':
            s.starttls(context=ssl.create_default_context())
            s.ehlo()
    except (OSError, smtplib.SMTPException, ValueError) as e:
        raise SmtpError('connect_failed', str(e)[:200])
    try:
        if s.has_extn('auth'):
            try:
                s.login(acc['username'], password)
            except UnicodeEncodeError:   # smtplib ASCII ister; UTF-8 kimlik bilgisi AUTH PLAIN ile gönderilir
                code, resp = s.docmd('AUTH', 'PLAIN ' + base64.b64encode(f"\0{acc['username']}\0{password}".encode()).decode())
                if code != 235:
                    raise smtplib.SMTPAuthenticationError(code, resp)
    except smtplib.SMTPAuthenticationError as e:
        s.close()
        raise SmtpError('auth_failed', str(e)[:200])
    except (OSError, smtplib.SMTPException, ValueError) as e:
        s.close()
        raise SmtpError('connect_failed', str(e)[:200])
    return s


def check(acc, password):
    s = _open(acc, password)
    try:
        s.quit()
    except Exception:
        pass


def build(acc, to, cc, bcc, subject, html, attachments, in_reply_to='', refs=''):
    """attachments: [{'filename', 'mime', 'data'}]. Dönüş: (EmailMessage, ham bayt)."""
    msg = EmailMessage()
    msg['From'] = formataddr((acc['name'] or '', acc['email']))
    if to:
        msg['To'] = ', '.join(formataddr((n, a)) for n, a in to)
    if cc:
        msg['Cc'] = ', '.join(formataddr((n, a)) for n, a in cc)
    msg['Subject'] = subject or ''
    msg['Date'] = formatdate(localtime=False)
    msg['Message-ID'] = make_msgid(domain=acc['email'].rsplit('@', 1)[-1])
    if in_reply_to:
        msg['In-Reply-To'] = in_reply_to
        msg['References'] = (refs + ' ' + in_reply_to).strip()
    msg.set_content(html_to_text(html) or ' ')
    msg.add_alternative(f'<!doctype html><html><body>{html}</body></html>', subtype='html')
    for a in attachments:
        main, _, sub = (a['mime'] or 'application/octet-stream').partition('/')
        msg.add_attachment(a['data'], maintype=main or 'application', subtype=sub or 'octet-stream', filename=a['filename'])
    return msg, msg.as_bytes()


def send(acc, password, msg, recipients):
    s = _open(acc, password)
    try:
        refused = s.send_message(msg, from_addr=acc['email'], to_addrs=recipients)
    except smtplib.SMTPRecipientsRefused:
        raise SmtpError('recipients_refused')
    except (OSError, smtplib.SMTPException, ValueError) as e:
        raise SmtpError('send_failed', str(e)[:200])
    finally:
        try:
            s.quit()
        except Exception:
            pass
    return list(refused)

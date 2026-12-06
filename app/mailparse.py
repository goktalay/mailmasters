"""Ham e-postayı (RFC 5322) veritabanına yazılacak alanlara ayırır."""
import email
import email.policy
import hashlib
import re
import time
from email.utils import getaddresses, parsedate_to_datetime
from html.parser import HTMLParser

from . import config

_WS = re.compile(r'\s+')


class _Text(HTMLParser):
    SKIP = {'script', 'style', 'head', 'title'}
    BLOCK = {'p', 'div', 'br', 'tr', 'li', 'h1', 'h2', 'h3', 'h4', 'table', 'blockquote'}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.out, self.skip = [], 0

    def handle_starttag(self, tag, attrs):
        if tag in self.SKIP:
            self.skip += 1
        elif tag in self.BLOCK:
            self.out.append('\n')

    def handle_endtag(self, tag):
        if tag in self.SKIP and self.skip:
            self.skip -= 1

    def handle_data(self, data):
        if not self.skip:
            self.out.append(data)


def html_to_text(html):
    p = _Text()
    try:
        p.feed(html)
        p.close()
    except Exception:
        pass
    lines = [_WS.sub(' ', line).strip() for line in ''.join(p.out).split('\n')]
    return re.sub(r'\n{3,}', '\n\n', '\n'.join(lines)).strip()


def _header(msg, name):
    try:
        v = msg.get(name)
        return _WS.sub(' ', str(v)).strip() if v is not None else ''
    except Exception:
        return ''


def _addrs(msg, name):
    try:
        values = [str(v) for v in msg.get_all(name, [])]
    except Exception:
        return []
    out = []
    for n, a in getaddresses(values):
        a = a.strip().lower()
        if '@' in a:
            out.append([_WS.sub(' ', n).strip(), a])
    return out


def _decode(part):
    try:
        return part.get_content()
    except Exception:
        raw = part.get_payload(decode=True) or b''
        return raw.decode(part.get_content_charset() or 'utf-8', 'replace')


def _walk(part, out):
    ctype = part.get_content_type()
    if ctype == 'message/rfc822':
        try:
            data = part.get_payload(0).as_bytes()
        except Exception:
            data = b''
        out['att'].append({'filename': part.get_filename() or 'ileti.eml', 'mime': ctype, 'data': data, 'cid': '', 'inline': 0})
        return
    if part.is_multipart():
        for sub in part.iter_parts():
            _walk(sub, out)
        return
    disp = (part.get_content_disposition() or '').lower()
    filename = part.get_filename()
    if ctype in ('text/plain', 'text/html') and disp != 'attachment' and not filename:
        key = 'text' if ctype == 'text/plain' else 'html'
        text = _decode(part)
        if isinstance(text, bytes):
            text = text.decode('utf-8', 'replace')
        out[key].append(text)
        return
    try:
        data = part.get_payload(decode=True) or b''
    except Exception:
        data = b''
    cid = (part.get('Content-ID') or '').strip().strip('<>')
    out['att'].append({'filename': _WS.sub(' ', filename or '').strip() or f'ek.{ctype.split("/")[-1]}', 'mime': ctype,
                       'data': data, 'cid': cid, 'inline': 1 if (cid and disp != 'attachment') else 0})


def parse(raw, fallback_date=None):
    msg = email.message_from_bytes(raw, policy=email.policy.default)
    out = {'text': [], 'html': [], 'att': []}
    try:
        _walk(msg, out)
    except Exception:
        pass
    html = '\n'.join(out['html'])[:config.MAX_BODY_CHARS]
    text = '\n'.join(out['text'])[:config.MAX_BODY_CHARS]
    if not text and html:
        text = html_to_text(html)[:config.MAX_BODY_CHARS]
    try:
        date = int(parsedate_to_datetime(str(msg.get('Date'))).timestamp())
    except Exception:
        date = int(fallback_date or time.time())
    if date <= 0 or date > time.time() + 2 * 86400:
        date = int(fallback_date or time.time())
    frm = _addrs(msg, 'From')
    message_id = _header(msg, 'Message-ID')
    return {
        'msgkey': message_id or 'sha1:' + hashlib.sha1(raw).hexdigest(),
        'message_id': message_id,
        'in_reply_to': _header(msg, 'In-Reply-To'),
        'refs': _header(msg, 'References'),
        'subject': _header(msg, 'Subject'),
        'from_name': frm[0][0] if frm else '',
        'from_addr': frm[0][1] if frm else '',
        'to': _addrs(msg, 'To'), 'cc': _addrs(msg, 'Cc'), 'bcc': _addrs(msg, 'Bcc'),
        'date': date, 'size': len(raw),
        'text': text, 'html': html,
        'snippet': _WS.sub(' ', text).strip()[:220],
        'attachments': out['att'],
    }

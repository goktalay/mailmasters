"""Bilinen posta sağlayıcılarının sunucu ayarları ve alan adından tahmin."""

PRESETS = {
    'gmail': {'label': 'Gmail', 'imap': ('imap.gmail.com', 993, 'ssl'), 'smtp': ('smtp.gmail.com', 465, 'ssl'), 'app_password': True,
              'help': 'https://myaccount.google.com/apppasswords', 'saves_sent': True},
    'yahoo': {'label': 'Yahoo', 'imap': ('imap.mail.yahoo.com', 993, 'ssl'), 'smtp': ('smtp.mail.yahoo.com', 465, 'ssl'), 'app_password': True,
              'help': 'https://login.yahoo.com/account/security'},
    'icloud': {'label': 'iCloud', 'imap': ('imap.mail.me.com', 993, 'ssl'), 'smtp': ('smtp.mail.me.com', 587, 'starttls'), 'app_password': True,
               'help': 'https://account.apple.com/account/manage'},
    'yandex': {'label': 'Yandex', 'imap': ('imap.yandex.com', 993, 'ssl'), 'smtp': ('smtp.yandex.com', 465, 'ssl'), 'app_password': True,
               'help': 'https://id.yandex.com/security/app-passwords'},
    'outlook': {'label': 'Outlook / Hotmail', 'imap': ('outlook.office365.com', 993, 'ssl'), 'smtp': ('smtp-mail.outlook.com', 587, 'starttls'),
                'oauth_only': True},
}
DOMAINS = {
    'gmail.com': 'gmail', 'googlemail.com': 'gmail',
    'yahoo.com': 'yahoo', 'yahoo.com.tr': 'yahoo', 'ymail.com': 'yahoo',
    'icloud.com': 'icloud', 'me.com': 'icloud', 'mac.com': 'icloud',
    'yandex.com': 'yandex', 'yandex.com.tr': 'yandex', 'yandex.ru': 'yandex',
    'outlook.com': 'outlook', 'hotmail.com': 'outlook', 'live.com': 'outlook', 'msn.com': 'outlook', 'outlook.com.tr': 'outlook',
}


# Kurumsal alan adları: posta bir bulut sağlayıcıda barınıyorsa MX kaydı onu gösterir (ör. Google Workspace → *.google.com)
MX_HINTS = (('gmail', ('google.com', 'googlemail.com')), ('outlook', ('outlook.com', 'office365.')), ('yandex', ('yandex.',)),
            ('icloud', ('icloud.com',)), ('yahoo', ('yahoodns.net',)))
CHOICES = [('gmail', 'Gmail / Google Workspace'), ('outlook', 'Outlook / Microsoft 365'), ('yahoo', 'Yahoo'), ('icloud', 'iCloud'),
           ('yandex', 'Yandex'), ('custom', 'Diğer (IMAP / SMTP)')]


def from_mx(domain, lookup=None):
    """Alan adının MX kayıtlarından sağlayıcıyı bulur; bulunamazsa ya da sorgu başarısızsa None."""
    try:
        hosts = (lookup or _mx_lookup)(domain)
    except Exception:
        return None
    for key, needles in MX_HINTS:
        if any(n in h for h in hosts for n in needles):
            return key
    return None


def _mx_lookup(domain):
    import httpx
    r = httpx.get('https://dns.google/resolve', params={'name': domain, 'type': 'MX'}, timeout=4)
    return [str(a.get('data', '')).lower().rstrip('.') for a in r.json().get('Answer', []) if a.get('type') == 15]


def _preset(key, detected):
    p = PRESETS[key]
    return {'provider': key, 'label': p['label'], 'cloud': True, 'detected': detected,
            'imap_host': p['imap'][0], 'imap_port': p['imap'][1], 'imap_sec': p['imap'][2],
            'smtp_host': p['smtp'][0], 'smtp_port': p['smtp'][1], 'smtp_sec': p['smtp'][2],
            'app_password': bool(p.get('app_password')), 'help': p.get('help', ''), 'oauth_only': bool(p.get('oauth_only'))}


def guess(email_addr, provider=None, mx=False):
    """provider verilmişse (kullanıcı seçti) o kullanılır; yoksa alan adı listesi, mx=True ise MX kayıtları, en son alan adından tahmin."""
    domain = email_addr.rsplit('@', 1)[-1].strip().lower()
    if provider in PRESETS:
        return _preset(provider, 'choice')
    if provider != 'custom':
        key = DOMAINS.get(domain)
        if key:
            return _preset(key, 'domain')
        key = from_mx(domain) if mx else None
        if key:
            return _preset(key, 'mx')
    return {'provider': 'custom', 'label': domain, 'cloud': False, 'detected': 'choice' if provider == 'custom' else 'guess',
            'imap_host': f'imap.{domain}', 'imap_port': 993, 'imap_sec': 'ssl',
            'smtp_host': f'smtp.{domain}', 'smtp_port': 465, 'smtp_sec': 'ssl',
            'app_password': False, 'help': '', 'oauth_only': False}

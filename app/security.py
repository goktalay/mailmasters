"""Posta hesabı parolalarının şifrelenmesi ve kullanıcının verdiği sunucu adreslerinin denetimi."""
import ipaddress
import os
import socket

from cryptography.fernet import Fernet

from . import config

IMAP_PORTS = {143, 993}
SMTP_PORTS = {25, 465, 587, 2525}
_fernet = None


class HostError(Exception):
    pass


def _key():
    env = os.environ.get('MM_SECRET_KEY', '').strip()
    if env:
        return env.encode()
    path = config.DATA_DIR / 'secret.key'
    if not path.exists():
        config.DATA_DIR.mkdir(parents=True, exist_ok=True)
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, 'wb') as f:
            f.write(Fernet.generate_key())
    return path.read_bytes().strip()


def fernet():
    global _fernet
    if _fernet is None:
        _fernet = Fernet(_key())
    return _fernet


def seal(text):
    return fernet().encrypt(text.encode())


def unseal(blob):
    return fernet().decrypt(bytes(blob)).decode()


def vet_host(host, port, allowed_ports):
    """Adı çözer ve bağlanılacak IP'yi döndürür; iç ağ adreslerini ve posta dışı portları reddeder."""
    host = (host or '').strip().lower().rstrip('.')
    if not host or len(host) > 253 or any(c.isspace() or c in '/@:' for c in host):
        raise HostError('bad_host')
    if not config.ALLOW_PRIVATE_HOSTS and int(port) not in allowed_ports:
        raise HostError('bad_port')
    try:
        infos = socket.getaddrinfo(host, int(port), type=socket.SOCK_STREAM)
    except OSError:
        raise HostError('dns_failed')
    ips = [i[4][0] for i in sorted(infos, key=lambda i: i[0] != socket.AF_INET)]   # IPv4 önce: IPv6 yolu olmayan sunucularda bağlantı takılmasın
    if not ips:
        raise HostError('dns_failed')
    if not config.ALLOW_PRIVATE_HOSTS:
        for ip in ips:
            a = ipaddress.ip_address(ip.split('%')[0])
            if not a.is_global:
                raise HostError('private_host')
    return ips[0]

"""Ek ön izlemesi için dönüştürmeler: Office → PDF (LibreOffice), Office → metin (yedek), arşiv içeriği, onaltılık döküm.

Hiçbir dosya çalıştırılmaz. LibreOffice kullanıcıdan gelen belgeyi ayrı bir geçici profil ve klasörde, süre sınırıyla açar;
makrolar başsız dönüştürmede çalışmaz. Sonuç PDF'ler içerik özetiyle (sha) önbelleğe alınır.
"""
import io
import logging
import os
import re
import shutil
import subprocess
import tarfile
import tempfile
import threading
import zipfile
from xml.etree import ElementTree as ET

from . import config

log = logging.getLogger('mailmasters.preview')

# LibreOffice'in PDF'e çevirebildiği türler (belge, tablo, sunum, çizim)
OFFICE_EXT = {'doc', 'docx', 'docm', 'dot', 'dotx', 'odt', 'ott', 'rtf', 'wpd', 'pages',
              'xls', 'xlsx', 'xlsm', 'xlsb', 'xlt', 'xltx', 'ods', 'ots', 'numbers',
              'ppt', 'pptx', 'pptm', 'pps', 'ppsx', 'pot', 'potx', 'odp', 'otp', 'key',
              'vsd', 'vsdx', 'odg', 'pub', 'cdr', 'emf', 'wmf', 'tif', 'tiff', 'psd', 'dxf', 'eps'}
ARCHIVE_EXT = {'zip', 'jar', 'apk', 'epub', 'tar', 'tgz', 'gz', 'bz2', 'tbz2', 'xz', 'txz'}
OFFICE_MAX = 60 * 1024 * 1024
OFFICE_TIMEOUT_S = 90
ENTRIES_MAX = 2000
_office_lock = threading.Lock()


def soffice():
    return shutil.which('soffice') or shutil.which('libreoffice')


def _cache_dir():
    d = config.DATA_DIR / 'preview-cache'
    d.mkdir(parents=True, exist_ok=True)
    return d


def office_pdf(sha, data, ext):
    """Belgeyi PDF'e çevirir; LibreOffice yoksa ya da dönüştürme başarısızsa None."""
    if not re.fullmatch(r'[0-9a-f]{16,128}', sha or '') or ext not in OFFICE_EXT:
        return None
    out = _cache_dir() / f'{sha}.pdf'
    if out.exists():
        return out.read_bytes()
    exe = soffice()
    if not exe or len(data) > OFFICE_MAX:
        return None
    with _office_lock:                                   # aynı anda tek dönüştürme: bellek sınırı ve profil kilidi
        if out.exists():
            return out.read_bytes()
        work = tempfile.mkdtemp(prefix='office-', dir=_cache_dir())
        try:
            src = os.path.join(work, 'belge.' + ext)
            with open(src, 'wb') as f:
                f.write(data)
            env = {'HOME': work, 'PATH': os.environ.get('PATH', '/usr/bin:/bin'), 'LANG': 'C.UTF-8', 'TMPDIR': work}
            r = subprocess.run(
                [exe, '--headless', '--norestore', '--nolockcheck', '--nodefault', '--nofirststartwizard',
                 f'-env:UserInstallation=file://{work}/profil', '--convert-to', 'pdf', '--outdir', work, src],
                env=env, cwd=work, timeout=OFFICE_TIMEOUT_S, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
            pdf = os.path.join(work, 'belge.pdf')
            if r.returncode != 0 or not os.path.exists(pdf):
                log.warning('office → pdf başarısız (%s): %s', ext, r.stderr.decode('utf-8', 'replace')[-300:])
                return None
            with open(pdf, 'rb') as f:
                blob = f.read()
            if not blob.startswith(b'%PDF-'):
                return None
            tmp = out.with_suffix('.tmp')
            tmp.write_bytes(blob)
            tmp.replace(out)
            return blob
        except (subprocess.TimeoutExpired, OSError) as e:
            log.warning('office → pdf başarısız (%s): %s', ext, e)
            return None
        finally:
            shutil.rmtree(work, ignore_errors=True)


# ---- LibreOffice yokken: belge metni (docx / pptx / xlsx / odf, yalnız standart kitaplık) -----------------

def _local(tag):
    return tag.rsplit('}', 1)[-1]


def _xml(z, name):
    with z.open(name) as f:
        return ET.parse(io.BytesIO(f.read(20 * 1024 * 1024))).getroot()      # ET dış varlık yüklemez; boyut sınırı zip bombasına karşı


def _paras(root, para='p', text='t'):
    out = []
    for p in root.iter():
        if _local(p.tag) == para:
            s = ''.join((t.text or '') if _local(t.tag) == text else ('\t' if _local(t.tag) == 'tab' else '') for t in p.iter()).strip()
            if s:
                out.append(s)
    return out


def _num(name):
    m = re.search(r'(\d+)\.xml$', name)
    return int(m.group(1)) if m else 0


def office_text(data, ext):
    """Belgenin düz metni ya da None (tanınmayan biçim)."""
    try:
        z = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile:
        return None
    try:
        names = set(z.namelist())
        if 'word/document.xml' in names:
            return '\n\n'.join(_paras(_xml(z, 'word/document.xml')))
        slides = sorted((n for n in names if re.fullmatch(r'ppt/slides/slide\d+\.xml', n)), key=_num)
        if slides:
            return '\n\n'.join(f'— Slayt {i} —\n' + '\n'.join(_paras(_xml(z, n))) for i, n in enumerate(slides, 1))
        sheets = sorted((n for n in names if re.fullmatch(r'xl/worksheets/sheet\d+\.xml', n)), key=_num)
        if sheets:
            shared = []
            if 'xl/sharedStrings.xml' in names:
                shared = [''.join(t.text or '' for t in si.iter() if _local(t.tag) == 't') for si in _xml(z, 'xl/sharedStrings.xml') if _local(si.tag) == 'si']
            out = []
            for i, n in enumerate(sheets, 1):
                rows = []
                for row in _xml(z, n).iter():
                    if _local(row.tag) != 'row':
                        continue
                    cells = []
                    for c in row:
                        v = next((x.text or '' for x in c.iter() if _local(x.tag) in ('v', 't')), '')
                        cells.append(shared[int(v)] if c.get('t') == 's' and v.isdigit() and int(v) < len(shared) else v)
                    if any(cells):
                        rows.append('\t'.join(cells))
                    if len(rows) >= 2000:
                        break
                out.append(f'— Sayfa {i} —\n' + '\n'.join(rows))
            return '\n\n'.join(out)
        if 'content.xml' in names:                                         # OpenDocument
            return '\n\n'.join(_paras(_xml(z, 'content.xml'), para='p', text='span') or
                               [''.join(_xml(z, 'content.xml').itertext())])
    except (ET.ParseError, KeyError, ValueError, zipfile.BadZipFile, RuntimeError):
        return None
    return None


# ---- arşiv içeriği -------------------------------------------------------------------------------

try:                                    # RAR, 7z, CAB, ISO…: sistemdeki libarchive ile (yoksa yalnız zip / tar okunur)
    import libarchive
except Exception:                       # paket ya da libarchive.so yok
    libarchive = None

ENTRY_MAX = 256 * 1024 * 1024           # arşivden çıkarılan tek dosyanın üst sınırı (sıkıştırma bombasına karşı)
TAR_EXT = ('tar', 'tgz', 'gz', 'bz2', 'tbz2', 'xz', 'txz')
RAW_EXT = ('gz', 'bz2', 'xz', 'zst', 'lz4', 'lzma')      # tek dosyalık sıkıştırma


def _walk(data, ext):
    """Arşivdeki öğeleri sırayla verir: (ad, boyut, klasör mü, okuyucu). Okuyucu en çok ENTRY_MAX bayt döndürür ya da None (çok büyük).
    Hiçbir şey diske açılmaz. Desteklenmeyen / bozuk arşivde ValueError."""
    def capped(chunks):
        buf, n = [], 0
        for c in chunks:
            n += len(c)
            if n > ENTRY_MAX:
                return None
            buf.append(bytes(c))
        return b''.join(buf)

    bio = io.BytesIO(data)
    if zipfile.is_zipfile(bio):
        z = zipfile.ZipFile(bio)
        for i in z.infolist():
            def read(i=i):
                if i.file_size > ENTRY_MAX:
                    return None
                with z.open(i) as fh:
                    return capped(iter(lambda: fh.read(1 << 20), b''))
            yield i.filename, i.file_size, i.is_dir(), read
        return
    if ext in TAR_EXT:
        try:
            t = tarfile.open(fileobj=io.BytesIO(data), mode='r:*')
        except tarfile.ReadError:
            t = None
        if t is not None:
            with t:
                for m in t:
                    def read(m=m):
                        fh = t.extractfile(m) if m.isfile() and m.size <= ENTRY_MAX else None
                        return capped(iter(lambda: fh.read(1 << 20), b'')) if fh else None
                    yield m.name, m.size, m.isdir(), read
            return
    if libarchive is None:
        raise ValueError('libarchive yok')
    for fmt in ((None, 'raw') if ext in RAW_EXT else (None,)):
        try:
            with (libarchive.memory_reader(data, format_name='raw') if fmt else libarchive.memory_reader(data)) as arc:
                for e in arc:
                    yield (e.pathname or 'data').replace('\\', '/'), e.size or 0, bool(e.isdir), (lambda e=e: capped(e.get_blocks()))
            return
        except libarchive.ArchiveError as err:
            last = err
    raise ValueError(str(last)[:200])


def archive_entries(data, ext):
    """Dönüş: {'entries': [{n, name, size, dir}], 'total', 'truncated'} ya da None. n: öğenin arşivdeki sırası (archive_entry için)."""
    out, total = [], 0
    try:
        for name, size, is_dir, _ in _walk(data, ext):
            if len(out) < ENTRIES_MAX:
                out.append({'n': total, 'name': name, 'size': size, 'dir': is_dir})
            total += 1
    except (zipfile.BadZipFile, tarfile.TarError, EOFError, OSError, ValueError, RuntimeError):
        if not out:
            return None
    return {'entries': out, 'total': total, 'truncated': total > len(out)}


_entry_cache, _entry_lock = {}, threading.Lock()      # son açılan arşiv dosyaları (ön izleme aynı dosyayı birkaç kez ister)


def archive_entry(key, data, ext, n):
    """Arşivin n. öğesi: (ad, içerik) ya da None (yok, klasör, şifreli, okunamadı). Çok büyükse (ad, None)."""
    with _entry_lock:
        if (key, n) in _entry_cache:
            return _entry_cache[(key, n)]
    found = None
    try:
        for i, (name, _size, is_dir, read) in enumerate(_walk(data, ext)):
            if i == n:
                found = None if is_dir else (name, read())
                break
    except (zipfile.BadZipFile, tarfile.TarError, EOFError, OSError, ValueError, RuntimeError):
        return None
    if found and found[1] is not None and len(found[1]) <= 32 * 1024 * 1024:
        with _entry_lock:
            while len(_entry_cache) >= 8:
                _entry_cache.pop(next(iter(_entry_cache)))
            _entry_cache[(key, n)] = found
    return found


# ---- son çare: dosya türü ve ilk baytlar ------------------------------------------------------------------

MAGIC = (
    (b'%PDF-', 'PDF belgesi'), (b'PK\x03\x04', 'ZIP tabanlı dosya'), (b'\x89PNG', 'PNG görseli'), (b'\xff\xd8\xff', 'JPEG görseli'),
    (b'GIF8', 'GIF görseli'), (b'Rar!', 'RAR arşivi'), (b"7z\xbc\xaf'\x1c", '7-Zip arşivi'), (b'\x1f\x8b', 'gzip sıkıştırılmış dosya'),
    (b'MZ', 'Windows çalıştırılabilir dosyası'), (b'\x7fELF', 'Linux çalıştırılabilir dosyası'), (b'\xd0\xcf\x11\xe0', 'Eski Office / OLE belgesi'),
    (b'SQLite format 3', 'SQLite veritabanı'), (b'ISO-10303-21', 'STEP 3B modeli'), (b'II*\x00', 'TIFF görseli'), (b'MM\x00*', 'TIFF görseli'),
    (b'BM', 'BMP görseli'), (b'OggS', 'Ogg ortam dosyası'), (b'ID3', 'MP3 ses dosyası'), (b'fLaC', 'FLAC ses dosyası'),
)


def describe(data):
    for sig, name in MAGIC:
        if data.startswith(sig):
            return name
    if data[4:8] == b'ftyp':
        return 'MP4 / HEIC ailesi ortam dosyası'
    return ''


def hexdump(data, limit=1024):
    lines = []
    for off in range(0, min(len(data), limit), 16):
        chunk = data[off:off + 16]
        lines.append(f'{off:08x}  {chunk.hex(" "):<47}  ' + ''.join(chr(b) if 32 <= b < 127 else '.' for b in chunk))
    return '\n'.join(lines)


def strings(data, limit=200):
    """İkili dosyadaki okunabilir metin parçaları."""
    found = re.findall(rb'[\x20-\x7e\xc2-\xf4\x80-\xbf]{6,}', data[:2 * 1024 * 1024])
    out = []
    for s in found[:limit * 3]:
        try:
            t = s.decode('utf-8').strip()
        except UnicodeDecodeError:
            continue
        if len(t) >= 6:
            out.append(t[:200])
        if len(out) >= limit:
            break
    return out

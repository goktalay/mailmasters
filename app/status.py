"""Sunucu durumu: durum çubuğundaki göstergeler için işlemci, bellek, disk, yük ve istek ölçümleri.

Örnekler yalnız bellekte tutulur (son ~10 dakika); makine adı, IP, süreç listesi gibi ayrıntılar verilmez.
"""
import collections
import os
import shutil
import threading
import time

from . import config

STEP_S = 5
KEEP = 120                                        # 120 × 5 sn = 10 dakika
_samples = collections.deque(maxlen=KEEP)         # (zaman, işlemci %, bellek %, 1 dk yük, istek/dk, ort. yanıt ms)
_lock = threading.Lock()
_started = time.time()
_thread = None
_req = [0, 0.0]                                   # son örnekten beri: istek sayısı, toplam süre (sn)
_last_cpu = None


def count_request(seconds):
    with _lock:
        _req[0] += 1
        _req[1] += seconds


def _cpu_times():
    try:
        with open('/proc/stat') as f:
            v = [int(x) for x in f.readline().split()[1:9]]
        return sum(v), v[3] + v[4]                # toplam, boşta (idle + iowait)
    except (OSError, ValueError, IndexError):
        return None


def _memory():
    """(toplam, kullanılan) bayt; okunamazsa (0, 0)."""
    try:
        info = {}
        with open('/proc/meminfo') as f:
            for line in f:
                k, _, rest = line.partition(':')
                info[k] = int(rest.split()[0]) * 1024
        total = info['MemTotal']
        return total, total - info.get('MemAvailable', info.get('MemFree', 0))
    except (OSError, ValueError, KeyError, IndexError):
        return 0, 0


def _rss():
    try:
        with open('/proc/self/status') as f:
            for line in f:
                if line.startswith('VmRSS:'):
                    return int(line.split()[1]) * 1024
    except (OSError, ValueError, IndexError):
        pass
    return 0


def _load():
    try:
        return os.getloadavg()[0]
    except (OSError, AttributeError):
        return 0.0


def sample():
    global _last_cpu
    cur, cpu = _cpu_times(), 0.0
    if cur and _last_cpu and cur[0] > _last_cpu[0]:
        cpu = 100.0 * (1 - (cur[1] - _last_cpu[1]) / (cur[0] - _last_cpu[0]))
    _last_cpu = cur
    total, used = _memory()
    with _lock:
        n, spent = _req
        _req[0], _req[1] = 0, 0.0
        _samples.append((int(time.time()), round(max(0.0, min(100.0, cpu)), 1), round(100.0 * used / total, 1) if total else 0.0,
                         round(_load(), 2), round(n * 60 / STEP_S, 1), round(1000 * spent / n, 1) if n else 0.0))


def _loop():
    while True:
        sample()
        time.sleep(STEP_S)


def ensure():
    """Örnekleyiciyi ilk istekte başlatır (testlerde ve içe aktarmada iş parçacığı açılmasın)."""
    global _thread
    with _lock:
        if _thread:
            return
        _thread = threading.Thread(target=_loop, name='mm-status', daemon=True)
    sample()
    _thread.start()


def snapshot():
    ensure()
    total, used = _memory()
    try:
        disk = shutil.disk_usage(config.DATA_DIR)
        disk = {'total': disk.total, 'used': disk.used}
    except OSError:
        disk = {'total': 0, 'used': 0}
    with _lock:
        rows = list(_samples)
    return {
        'version': config.VERSION, 'uptime': int(time.time() - _started), 'cpus': os.cpu_count() or 1, 'step': STEP_S,
        'memory': {'total': total, 'used': used, 'app': _rss()}, 'disk': disk,
        'series': {'t': [r[0] for r in rows], 'cpu': [r[1] for r in rows], 'mem': [r[2] for r in rows], 'load': [r[3] for r in rows],
                   'rpm': [r[4] for r in rows], 'ms': [r[5] for r in rows]},
    }

"""Firecrawl: imobiliare.ro через API вместо браузера (24.12.2026).

С 18.11.2026 Camoufox на раннере стабильно ловит блок DataDome, источник лежал.
Firecrawl отдаёт листинг со всеми данными за 1 кредит (проверено 24.12).
Бесплатный тариф 1000 страниц в месяц общий с Белградом (halooglasi, 22 в сутки),
поэтому здесь один обход в сутки (~6 страниц) и потолок 9 страниц в день.
Учёт в data/firecrawl_usage.json. Без env FIRECRAWL_API_KEY работает старый путь.
"""
import json
import os
import sys
import threading
import time
from datetime import datetime, timezone

import requests

KEY = os.environ.get('FIRECRAWL_API_KEY', '').strip()
ENABLED = bool(KEY)
API = 'https://api.firecrawl.dev/v2/scrape'
DAILY_CAP = int(os.environ.get('FIRECRAWL_DAILY_CAP') or 9)  # 9 × 31 = 279, остальное Белград
SWEEP_EVERY_H = 20
USAGE_PATH = os.path.join(os.environ.get('CLUJ_DATA', '/Users/dodo/cluj-monitor-cloud/data'),
                          'firecrawl_usage.json')
_lock = threading.Lock()
MIN_GAP_S = 6.5  # бесплатный тариф режет частоту: 24.12 подряд идущие страницы ловили 429
_last = [0.0]


class Resp:
    def __init__(self, text, status_code):
        self.text, self.status_code = text, status_code
        self.content = text.encode('utf-8')


def _load():
    try:
        with open(USAGE_PATH) as f:
            u = json.load(f)
    except Exception:
        u = {}
    today = datetime.now(timezone.utc).strftime('%Y-%m-%d')
    if u.get('day') != today:
        u['day'], u['used'] = today, 0
    return u


def _save(u):
    tmp = USAGE_PATH + '.tmp'
    with open(tmp, 'w') as f:
        json.dump(u, f)
    os.replace(tmp, USAGE_PATH)


def remaining():
    return max(0, DAILY_CAP - _load()['used'])


def hours_since_sweep():
    return (time.time() - (_load().get('last_sweep') or 0)) / 3600


def mark_sweep():
    with _lock:
        u = _load()
        u['last_sweep'] = time.time()
        _save(u)


def get(url, attempts=3):
    """Сырой HTML → Resp(text, код сайта) либо None (лимит, отказ API)."""
    with _lock:
        for i in range(attempts):
            u = _load()
            if u['used'] >= DAILY_CAP:
                print(f'  firecrawl: daily cap {DAILY_CAP} reached', file=sys.stderr)
                return None
            time.sleep(max(0, _last[0] + MIN_GAP_S - time.time()))
            _last[0] = time.time()
            try:
                r = requests.post(API, headers={'Authorization': f'Bearer {KEY}'}, timeout=90,
                                  json={'url': url, 'formats': ['rawHtml'], 'maxAge': 0,
                                        'timeout': 75000, 'proxy': 'auto'})
                d = r.json()
                if r.status_code == 200 and d.get('data'):
                    x = d['data']
                    m = x.get('metadata') or {}
                    u['used'] += int(m.get('creditsUsed') or 1)
                    _save(u)
                    html = x.get('rawHtml') or ''
                    if 'Just a moment' not in html[:3000]:
                        return Resp(html, int(m.get('statusCode') or 200))
                    code = 'CHALLENGE'
                else:
                    code = f'{r.status_code} {d.get("code") or ""}'
                    if r.status_code in (401, 402, 403):  # ключ или месячный лимит
                        print(f'  firecrawl: {code}', file=sys.stderr)
                        return None
            except Exception as e:
                code = type(e).__name__
            print(f'  firecrawl try {i + 1}: {code} {url[:80]}', file=sys.stderr)
            time.sleep(25 if code.startswith('429') else 4 * (i + 1))
    return None

"""Local homework adaptation: bounded, read-only crawl with HTTP provenance."""
import os
import random
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import urljoin, urlparse

import requests
from dotenv import load_dotenv
from cache import load_fetch_cache, save_fetch_cache
from robots import Robots
from seo import extract_links, extract_page

load_dotenv(Path(__file__).parent / 'config.env')
DEFAULT_UA = os.getenv('USER_AGENT', 'SEOAgencyCrawler/1.0')
_tls = threading.local()


def _host(url):
    host = (urlparse(url).hostname or '').lower()
    return host[4:] if host.startswith('www.') else host


def load_proxies(proxy=None, proxy_file=None):
    if proxy:
        return [proxy.strip()]
    if proxy_file:
        return [x.strip() for x in Path(proxy_file).read_text(encoding='utf-8').splitlines() if x.strip() and not x.lstrip().startswith('#')]
    value = os.getenv('PROXY', '').strip()
    return [value] if value else []


def _session():
    if not hasattr(_tls, 'session'):
        _tls.session = requests.Session()
        _tls.session.headers.update({'User-Agent': DEFAULT_UA})
    return _tls.session


def _fetch(url, domain, delay, rotate_ua, proxies, retries=3):
    cached = load_fetch_cache(url, domain)
    if cached is not None:
        cached['from_cache'] = True
        return cached
    record = {'url':url, 'final_url':url, 'status_code':0, 'content_type':'',
              'x_robots':'', 'response_time':None, 'redirect_chain':[], 'from_cache':False,
              'html':None, 'error':''}
    if rotate_ua:
        record['error'] = 'Ротация UA отключена в локальном ДЗ; используйте один явный USER_AGENT.'
        return record
    session = _session()
    request_proxies = None
    if proxies:
        selected = random.choice(proxies)
        request_proxies = {'http':selected, 'https':selected}
    for attempt in range(retries):
        current = url
        chain = []
        try:
            started = time.monotonic()
            for hop in range(6):
                response = session.get(current, timeout=30, proxies=request_proxies,
                                       allow_redirects=False, stream=True)
                with response:
                    status = response.status_code
                    ctype = response.headers.get('Content-Type','').split(';')[0].strip().lower()
                    record.update(final_url=current, status_code=status, content_type=ctype,
                                  x_robots=response.headers.get('X-Robots-Tag',''))
                    if status in (301,302,303,307,308):
                        destination = urljoin(current, response.headers.get('Location',''))
                        chain.append({'url':current,'status':status,'location':destination})
                        record['redirect_chain'] = chain
                        if urlparse(destination).scheme not in ('http','https') or _host(destination) != domain:
                            record['error'] = 'Внешний редирект: обход ограничен исходным доменом.'
                            return record
                        if hop == 5:
                            record['error'] = 'Превышен лимит редиректов.'
                            return record
                        current = destination
                        time.sleep(delay)
                        continue
                    if status >= 500:
                        raise requests.HTTPError(f'HTTP {status}')
                    if status >= 400:
                        record['error'] = f'HTTP {status}'
                        return record
                    if ctype not in ('text/html','application/xhtml+xml'):
                        record['error'] = 'Не HTML: тело не скачивалось и не разбиралось.'
                        return record
                    content = bytearray()
                    for chunk in response.iter_content(chunk_size=65536):
                        content.extend(chunk)
                        if len(content) > 5_000_000:
                            record['error'] = 'HTML больше 5 МБ; чтение остановлено.'
                            return record
                    encoding = response.encoding
                    if not encoding or encoding.lower() == 'iso-8859-1':
                        encoding = 'utf-8'
                    html = bytes(content).decode(encoding, errors='replace')
                    if len(content) < 2000 and 'document.cookie' in html:
                        record['error'] = 'Получена JS/cookie-заглушка; автоматически не преодолевается.'
                        return record
                    record.update(html=html, error='', response_time=round(time.monotonic()-started,3))
                    save_fetch_cache(record, domain)
                    return record
            record['error'] = 'Цепочка редиректов не завершилась.'
            return record
        except requests.RequestException as exc:
            # Do not print exception URLs: proxy credentials may occur in them.
            record['error'] = type(exc).__name__
            if attempt+1 < retries:
                time.sleep(2*(attempt+1))
        finally:
            time.sleep(delay)
    return record


def crawl(domain, max_pages=100, delay=1.0, threads=1, rotate_ua=False,
          proxy=None, proxy_file=None, xpath_map=None, retries=3,
          respect_robots=True, start_url=None):
    domain = _host(domain if '://' in domain else 'https://'+domain)
    if not domain or '/' in domain or max_pages<1 or threads<1 or retries<1 or delay<0:
        raise ValueError('Проверьте домен и положительные ограничения обхода.')
    start_url = start_url or f'https://{domain}/'
    if urlparse(start_url).scheme not in ('http','https') or _host(start_url) != domain:
        raise ValueError('Стартовый URL должен принадлежать указанному домену.')
    proxies = load_proxies(proxy, proxy_file)
    robots = Robots(start_url, user_agent=DEFAULT_UA.split('/')[0],
                    proxies={'http':proxies[0],'https':proxies[0]} if proxies else None)
    if respect_robots and robots.error:
        raise RuntimeError('Не удалось проверить robots.txt: '+robots.error)
    visited, results, frontier, depths = set(), [], [start_url], {start_url:0}
    with ThreadPoolExecutor(max_workers=threads) as executor:
        while frontier and len(visited)<max_pages:
            batch=[]
            for url in frontier:
                if url not in visited and url not in batch and (not respect_robots or robots.allowed(url)):
                    batch.append(url)
                if len(visited)+len(batch)>=max_pages:
                    break
            if not batch:
                break
            visited.update(batch)
            frontier=[]
            fetched=executor.map(lambda url:_fetch(url,domain,delay,rotate_ua,proxies,retries),batch)
            for record in fetched:
                url=record['url']
                print(f"[{len(results)+1}] {record['status_code'] or 'ERR'} {url}")
                if record['error']:
                    row={'url':url,'status_code':record['status_code'],'content_type':record['content_type'],
                         'indexable':'Неизвестно','indexability_status':record['error'],
                         'crawl_depth':depths[url]}
                else:
                    row=extract_page(record['html'],record['final_url'],status_code=record['status_code'],
                                     content_type=record['content_type'],x_robots=record['x_robots'],
                                     response_time=record['response_time'],crawl_depth=depths[url],
                                     xpath_map=xpath_map,robots_blocked=not robots.allowed(record['final_url']))
                    row['url']=url
                    visited.add(record['final_url'])
                    for link in extract_links(record['html'],record['final_url']):
                        if _host(link)==domain and link not in visited and (not respect_robots or robots.allowed(link)):
                            depths.setdefault(link,depths[url]+1)
                            frontier.append(link)
                row.update(final_url=record['final_url'],from_cache=record['from_cache'],
                           x_robots_tag=record['x_robots'],error=record['error'],
                           redirect_chain=' | '.join(f"{x['status']} {x['url']} → {x['location']}" for x in record['redirect_chain']))
                results.append(row)
    return results

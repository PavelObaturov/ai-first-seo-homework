"""Bounded same-host sitemap loader; records partial reads explicitly."""
import gzip
import io
import hashlib
from pathlib import Path
import xml.etree.ElementTree as ET
from urllib.parse import urlsplit
import requests
from sources import norm
MAX_BYTES=12*1024*1024

def fetch_public(url,domain,max_bytes=MAX_BYTES):
    p=urlsplit(url)
    if p.scheme!='https' or p.hostname!=domain or p.username or p.password or p.port not in (None,443):
        raise ValueError('Fetch must stay on selected HTTPS hostname')
    with requests.get(url,timeout=(10,25),allow_redirects=False,stream=True,
                      headers={'User-Agent':'SEO-agency-course-readonly/1.0'}) as r:
        if r.status_code!=200: raise ValueError('HTTP '+str(r.status_code))
        chunks=[]; size=0
        for chunk in r.iter_content(65536):
            size+=len(chunk)
            if size>max_bytes: raise ValueError('Response exceeds byte limit')
            chunks.append(chunk)
    return b''.join(chunks)

def parse_map(data):
    if data[:2]==b'\x1f\x8b':
        with gzip.GzipFile(fileobj=io.BytesIO(data)) as f: data=f.read(MAX_BYTES+1)
        if len(data)>MAX_BYTES: raise ValueError('Decompressed sitemap exceeds byte limit')
    if b'<!DOCTYPE' in data.upper() or b'<!ENTITY' in data.upper():
        raise ValueError('XML declarations are not supported')
    root=ET.fromstring(data)
    kind=root.tag.rsplit('}',1)[-1]
    child='sitemap' if kind=='sitemapindex' else 'url' if kind=='urlset' else None
    if child is None: raise ValueError('Unexpected sitemap root')
    locs=[]
    for item in root:
        if item.tag.rsplit('}',1)[-1]!=child: continue
        for loc in item:
            if loc.tag.rsplit('}',1)[-1]=='loc' and loc.text:
                locs.append(norm(loc.text.strip())); break
    return kind,locs

def load_sitemap(url,domain,max_maps=10,max_urls=100000,save_dir=None):
    queue=[url]; visited=set(); urls=set(); errors=[]; files=[]
    while queue and len(visited)<max_maps:
        current=queue.pop(0)
        if current in visited: continue
        visited.add(current)
        try:
            raw=fetch_public(current,domain)
            if save_dir is not None:
                target=Path(save_dir)/('sitemap_'+hashlib.sha256(current.encode()).hexdigest()[:16]+'.xml')
                with target.open('xb') as file: file.write(raw)
                files.append({'url':current,'path':str(target),'sha256':hashlib.sha256(raw).hexdigest()})
            kind,locs=parse_map(raw)
            if kind=='sitemapindex':
                queue.extend(x for x in locs if x not in visited)
            else:
                for loc in locs:
                    if urlsplit(loc).hostname!=domain:
                        errors.append({'url':current,'error':'URL outside hostname'}); continue
                    if loc not in urls and len(urls)>=max_urls:
                        errors.append({'url':current,'error':'URL count limit'}); break
                    urls.add(loc)
        except (requests.RequestException,ValueError,ET.ParseError,OSError):
            errors.append({'url':current,'error':'Sitemap unavailable or invalid'})
    return urls,{'requested_url':url,'fetched_maps':sorted(visited),'urls':len(urls),
                 'errors':errors,'pending_maps':len(queue),'complete':not errors and not queue,'files':files}

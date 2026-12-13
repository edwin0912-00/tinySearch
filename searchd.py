#!/usr/bin/env python3
"""Loopback search and transfer API for the tinySearch clients.

Optional providers and host integrations run only when configured and requested.
"""
import contextlib, json, os, re, subprocess, sys, threading, time, urllib.error, urllib.request, uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import unquote

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import group, hostcfg, torrents, tsearch, mcp  # noqa: E402

CFG, PORT, CORE, ENGINE, CLIENT = None, 8896, None, None, None   # all set from config.json by configure() below
STATE = os.path.expanduser('~/Library/Application Support/tinySearch/jobs.json')
GAP, CACHE_TTL, KEEP = 10.0, 600, 60
LOW_DISK = 10 * 2 ** 30   # below this much free space a new download starts paused (spec: errors)
FILES_WAIT = 20           # seconds a magnet may take to deliver its file list when the caller wants paused / files

# name -> (label, what it covers, function(q, orig, job))
SOURCES = {
    'jacred': ('jac.red', 'multiple catalogs', lambda j: tsearch.jacred(j['q'], j['orig'])),
    'apibay': ('The Pirate Bay', 'apibay.org', lambda j: tsearch.apibay(j['q'], j['orig'])),
    'torrentscsv': ('torrents-csv', 'DHT index', lambda j: tsearch.torrentscsv(j['q'], j['orig'])),
    'knaben': ('Knaben', '1337x, Nyaa, YTS, TPB…', lambda j: tsearch.knaben(j['q'], j['orig'])),
    'eztv': ('EZTV', 'serials by IMDb id', lambda j: tsearch.eztv(j['q'], j['orig'], j.get('imdb', ''))),
    'therarbg': ('TheRARBG', 'films, series, books, games, software', lambda j: tsearch.therarbg(j['q'], j['orig'])),
    'audiobookbay': ('AudioBookBay', 'audiobooks', lambda j: tsearch.audiobookbay(j['q'], j['orig'])),
    'nyaa': ('Nyaa', 'anime, manga, books, music', lambda j: tsearch.nyaa(j['q'], j['orig'])),
    'limetorrents': ('LimeTorrents', 'games, software, films, music', lambda j: tsearch.limetorrents(j['q'], j['orig'])),
    'yts': ('YTS', 'films, small encodes (VPN)', lambda j: tsearch.yts(j['q'], j['orig'])),
    'rutor': ('rutor', 'films, music, software, books (VPN)', lambda j: tsearch.rutor(j['q'], j['orig'])),
    'bt4g': ('BT4G', 'DHT search, no seeders (VPN)', lambda j: tsearch.bt4g(j['q'], j['orig'])),
}
BASE_DEFAULT = ['jacred', 'apibay', 'torrentscsv', 'knaben', 'therarbg', 'limetorrents', 'nyaa', 'audiobookbay']
DEFAULT = list(BASE_DEFAULT)   # configure() fits it to the host

# An optional compatible core can handle its own catalog search and title matching.
CORE_COVERS = ('jacred', 'apibay', 'knaben')


def core_search(j):
    """The film lists or the free-text search of the tinyTV core on this host (see CORE_COVERS): rows as tsearch.row makes them, marked `vetted` (the core's filter
    has seen them). A refusal of the core or of an index is an error with its reason, never an empty list."""
    if not CORE: raise RuntimeError('на цьому сервері немає ядра tinyTV')
    if j['film']: d = post(CORE + '/api/kino/torrents', {'title': j['q'], 'original': j['orig'], 'imdb': j.get('imdb', ''), 'year': j.get('year', 0)}, timeout=100)
    else: d = post(CORE + '/api/kino/torrents/any', {'q': j['q']}, timeout=100)
    if isinstance(d, dict):   # {error, sources, indexes}: no index answered
        raise RuntimeError(str(d.get('error') or 'ядро не відповіло')[:300])
    rows = []
    for t in d:
        r = tsearch.row(t.get('title', ''), tsearch.gib(t.get('size') or ''), t.get('seeds'), t.get('peers'), t.get('tracker') or 'core', t.get('magnet') or '',
                        topic=t.get('topic'), url=t.get('url'), voices=t.get('voices'), seasons=t.get('seasons'), index=t.get('index'))
        if t.get('quality'): r['quality'] = t['quality']   # the core read it from the index's own field
        if t.get('hdr'): r['hdr'] = True
        r['vetted'] = True
        rows.append(r)
    try:   # which index said what, for the job's source chips: the core's registry
        st = json.loads(urllib.request.urlopen(CORE + '/api/state', timeout=5).read()).get('kino') or {}
        torrents = next((s for s in st.get('sources') or [] if s.get('id') == 'torrents'), {})
        j['sources']['core']['parts'] = [{k: p.get(k) for k in ('id', 'label', 'state', 'why', 'n')} for p in torrents.get('parts') or []]
        
    except Exception: pass
    return rows


def core_fits(j, titles):
    """The core's one rule «this release names this film» for rows that came from sources only searchd has: {title: bool}. None when the core cannot be asked."""
    if not CORE or not titles: return None
    try:
        d = post(CORE + '/api/kino/names', {'title': j['q'], 'original': j['orig'], 'imdb': j.get('imdb', ''), 'year': j.get('year', 0), 'titles': titles}, timeout=20)
        fits = d.get('fits')
        return dict(zip(titles, fits)) if isinstance(fits, list) and len(fits) == len(titles) else None
    except Exception: return None


SOURCES['core'] = ('Compatible core', 'catalog search through a configured core', core_search)

gates = {s: threading.Lock() for s in SOURCES}
health = {s: {'last': 0.0, 'ms': None, 'ok': None, 'err': '', 'n': None} for s in SOURCES}
cache, jobs, jlock = {}, {}, threading.Lock()


def load():
    try:
        for j in json.load(open(STATE)): jobs[j['id']] = j
    except Exception: pass


def save():
    os.makedirs(os.path.dirname(STATE), exist_ok=True)
    with jlock: data = sorted(jobs.values(), key=lambda j: j['created'])[-KEEP:]
    tmp = STATE + '.tmp'
    with open(tmp, 'w') as f: json.dump(data, f, ensure_ascii=False)
    os.replace(tmp, STATE)


def fetch(src, job):
    """One request to one source, through its 10 s gate; the same query within 10 min comes from the cache."""
    key = (src, job['q'].lower().strip(), job['orig'].lower().strip(), job.get('imdb', ''))
    hit = cache.get(key)
    if hit and time.time() - hit[0] < CACHE_TTL: return hit[1], True
    with gates[src]:   # queued jobs wait here; the gate is the only pacing, there is no retry loop
        wait = GAP - (time.time() - health[src]['last'])
        if wait > 0:
            job['sources'][src]['state'] = 'wait'; time.sleep(wait)
        job['sources'][src]['state'] = 'run'
        t = time.time(); health[src]['last'] = t
        try:
            rows = SOURCES[src][2](job)
            health[src].update(ok=True, err='', ms=int((time.time() - t) * 1000), n=len(rows))
            cache[key] = (time.time(), rows); return rows, False
        except Exception as e:
            health[src].update(ok=False, err=str(e)[:120], ms=int((time.time() - t) * 1000)); raise


def publish(job, items):
    """Put merged rows into the job: a row whose hash is already in the client gets `have`, and the rows are folded into
    work cards (top 30, each with at most 40 rows). Rows are copied: the originals sit in the 10 min cache and keep no mark."""
    try: hv = CLIENT.have([r.get('hash') for r in items])
    except Exception: hv = {}   # Transmission is down: the search still works, its rows just have no mark
    rows = [dict(r, have=hv[r['hash'].lower()]) if r.get('hash') and r['hash'].lower() in hv else dict(r) for r in items]
    try: works = [dict(w, rows=w['rows'][:40]) for w in group.works(rows)[:30]]
    except Exception as e: works = []; job['works_error'] = str(e)[:120]   # a grouping bug must not hide the rows
    with jlock: job['count'] = len(rows); job['items'] = rows[:80]; job['works'] = works


def run(job):
    lists, names = {}, [tsearch.norm(x) for x in (job['q'], job['orig']) if x] if job['film'] else []
    fits = {}   # title -> does it name the film, from the core's one rule (rows of the sources only searchd has)

    def merged():   # jac.red indexes only video: if it found the title, this is a film or a series and quality ranks first
        vetted = [lists[s] for s in job['sources'] if s in lists and s == 'core']   # the core's rows: its filter has seen them already
        rest = [lists[s] for s in job['sources'] if s in lists and s != 'core']
        video = bool(lists.get('jacred')) or job['film'] or any(r.get('index') == 'jacred' for l in vetted for r in l)
        own = names
        if CORE and job['film'] and rest:   # ONE rule for a film's rows: the core's. searchd's own name test only while the core cannot be asked.
            titles = sorted({r['title'] for l in rest for r in l if r['title'] not in fits})
            got = core_fits(job, titles) if titles else {}
            if got is not None:
                fits.update(got); rest = [[r for r in l if fits.get(r['title'])] for l in rest]; own = []
        a = tsearch.merge(vetted, [], video=video) if vetted else []
        b = tsearch.merge(rest, own, video=video) if rest else []
        return tsearch.merge([a, b], [], video=video) if a and b else a or b

    def one(src):
        st = job['sources'][src]; t = time.time()
        try:
            rows, cached = fetch(src, job)
            lists[src] = rows
            st.update(state='ok', n=len(rows), cached=cached)
        except Exception as e:
            st.update(state='err', err=str(e)[:120])
        st['ms'] = int((time.time() - t) * 1000)
        publish(job, merged())
    ts = [threading.Thread(target=one, args=(s,), daemon=True) for s in job['sources']]
    for t in ts: t.start()
    for t in ts: t.join()
    # the final merge: sources finish in any order (cached ones within milliseconds), so a progressive merge can land last
    try: publish(job, merged())
    except Exception: pass   # keep what the progressive merges produced
    job['state'] = 'done'; job['ms'] = int((time.time() - job['created']) * 1000); save()


def create(b):
    q = re.sub(r'^\s*(пошукай|знайди|шукай)( в інтернеті| в мережі| торент(ом)?)?\s*[:,-]?\s*', '', (b.get('q') or '').strip(), flags=re.I)
    if not q: return {'error': 'Порожній запит'}
    srcs = [s for s in (b.get('sources') or DEFAULT) if s in SOURCES]
    if b.get('imdb') or re.search(r'tt\d{5,9}', q): srcs.append('eztv')
    if CORE:   # the core's search stands for jac.red, RuTracker, The Pirate Bay and Knaben (see CORE_COVERS)
        if any(s in CORE_COVERS for s in srcs) and 'core' not in srcs: srcs.insert(0, 'core')
        srcs = [s for s in srcs if s not in CORE_COVERS]
    else: srcs = [s for s in srcs if s != 'core']   # no core on this host: the four are asked here
    job = {'id': uuid.uuid4().hex[:8], 'q': q, 'orig': (b.get('orig') or '').strip(), 'film': bool(b.get('film')),
           'imdb': b.get('imdb') or '', 'from': (b.get('from') or 'web')[:40], 'created': time.time(), 'state': 'run',
           'count': 0, 'items': [], 'sources': {s: {'state': 'queue', 'label': SOURCES[s][0]} for s in dict.fromkeys(srcs)}}
    with jlock: jobs[job['id']] = job
    th = threading.Thread(target=run, args=(job,), daemon=True); th.start()
    if b.get('wait'): th.join(90)
    return job


def summary(j):
    top = j['items'][0] if j.get('items') else None
    return {k: j.get(k) for k in ('id', 'q', 'from', 'created', 'state', 'count', 'ms')} | \
        {'top': top and {k: top.get(k) for k in ('title', 'quality', 'seeds', 'size_gb', 'tv_ok')}}


def post(url, data, timeout=30):
    r = urllib.request.Request(url, data=json.dumps(data).encode(), headers={'Content-Type': 'application/json'})
    with urllib.request.urlopen(r, timeout=timeout) as x: return json.loads(x.read() or b'{}')


class Bad(Exception):
    """A refusal with a readable reason and an HTTP code: the handler sends {'error': reason}, MCP shows the text."""
    def __init__(self, msg, code=400):
        super().__init__(msg); self.code = code


@contextlib.contextmanager
def trerr():
    """Wrap every Transmission call: the daemon not answering is one readable 502, a request it refuses is a 400."""
    try: yield
    except urllib.error.HTTPError as e: raise Bad('Transmission не працює: HTTP %s' % e.code, 502) from None
    except OSError as e: raise Bad('Transmission не працює: %s' % (getattr(e, 'reason', None) or e), 502) from None
    except RuntimeError as e: raise Bad('Transmission відхилив запит: ' + str(e).replace('Transmission: ', '', 1), 400) from None


def tv_peer():
    """The tinySearch of another host, asked to play on its TV when this host has no tinyTV core (spec: errors)."""
    return next((p['url'].rstrip('/') for p in CFG['peers'] if isinstance(p, dict) and p.get('url')), '')


def magnet_of(b, by_topic=True):
    """Return the row magnet or resolve its optional release page."""
    m = b.get('magnet') or ''
    if not m and b.get('page'): m = tsearch.resolve(b['page'])
    if not m and by_topic and b.get('topic'): m = topic_magnet(str(b['topic']))
    return m


def topic_magnet(topic):
    """Resolve an optional topic through a configured compatible core."""
    if not CORE: raise Bad('Topic lookup needs a compatible core; provide a magnet or release URL', 409)
    d = post(CORE + '/api/kino/rt/magnet', {'topic': topic}, timeout=40)
    if d.get('magnet'): return d['magnet']
    raise Bad(str(d.get('error') or 'Не знайшов магнет у роздачі')[:300], 502)


def core_call(to, path, data, b, m):
    """Forward optional watch or inbox actions to a configured core or peer."""
    if CORE: return post(CORE + path, data)
    peer = tv_peer()
    if not peer or b.get('hop'): raise Bad('На цьому сервері немає ТВ', 409)
    body = {k: v for k, v in (('to', to), ('magnet', m), ('topic', b.get('topic')), ('title', b.get('title')),
                              ('from', b.get('from') or 'search'), ('hop', 1)) if v}
    try: return post(peer + '/api/act', body, timeout=40)
    except urllib.error.HTTPError as e:   # the peer answered {error} with 4xx/5xx: pass its reason on
        try: return json.loads(e.read())
        except ValueError: raise Bad('Сервер-сусід: HTTP %s' % e.code, 502) from None
    except OSError as e: raise Bad('Сервер-сусід не відповідає: %s' % (getattr(e, 'reason', None) or e), 502) from None


def act(b):
    """Apply a download or optional watch/inbox action."""
    to = b.get('to')
    if to == 'download': return add(b)
    m = magnet_of(b, by_topic=to != 'tv')   # resolve a topic only through the optional core
    if to == 'magnet': return {'magnet': m} if m else {'error': 'Не знайшов магнет'}
    if not m and not b.get('topic'): return {'error': 'Не знайшов магнет'}
    if to == 'tv': return core_call(to, '/api/kino/torrent/use', {'magnet': m, 'from': b.get('from', 'search')} if m else {'topic': b.get('topic')}, b, m)
    if to == 'inbox': return core_call(to, '/api/kino/inbox', {'add': {'title': b.get('title') or 'Торент', 'magnet': m, 'from': b.get('from', 'search')}}, b, m)
    return {'error': 'Невідома дія'}


def idx(v):
    """A JSON list of file numbers, or None."""
    if v is None: return None
    if not isinstance(v, list) or any(not isinstance(i, int) or isinstance(i, bool) or i < 0 for i in v): raise Bad('Файли - це список номерів')
    return v


def parse_id(tid):
    """'tr:12' -> ('tr', 12); 'tv:<40 hex>' -> ('tv', hash). Anything else is refused: the hash goes into an engine URL."""
    kind, _, ref = str(tid).partition(':')
    if kind == 'tr' and re.fullmatch(r'[0-9]{1,9}', ref): return kind, int(ref)
    if kind == 'tv' and re.fullmatch(r'[0-9a-f]{40}', ref): return kind, ref
    raise Bad('Невідомий id: ' + str(tid)[:60], 404)


def free_bytes():
    """Free space of the download folder; None when Transmission cannot tell (the folder is not created yet)."""
    try: return CLIENT.tr.free_space(CFG['download_dir'])
    except RuntimeError: return None


def wait_files(tid):
    """The file list of a just-added magnet is empty until its metadata arrives (seconds): poll for at most FILES_WAIT s."""
    end = time.time() + FILES_WAIT
    while True:
        try: fl = CLIENT.tr.files(tid)
        except IndexError: return []   # removed meanwhile
        if fl or time.time() >= end: return fl
        time.sleep(0.5)


def settle(tid, stopping):
    """torrent-stop lands about 0.2 s late (measured, Transmission 4.1.3) and a start sent before it lands is lost, so after
    a stop wait until the torrent reads stopped (3 s at most). Returns its row; the real name comes with the metadata."""
    end = time.time() + 3
    while True:
        row = CLIENT.tr.list([tid])
        if not stopping or not row or row[0]['state'] in ('paused', 'error', 'done') or time.time() >= end: return row
        time.sleep(0.05)


def add(b):
    """POST /api/torrents/add {magnet|page|topic, files?: [idx to download], paused?, title?} -> {id, hash, name, duplicate[, warning]}.
    A paused magnet never fetches its file list (measured, Transmission 4.1.3), so `paused` or `files` first start the
    torrent, wait for the list (FILES_WAIT s), apply the selection and stop it again. Under 10 GB free it is added paused."""
    m = magnet_of(b).strip()
    if not m: raise Bad('Не знайшов магнет')
    if not m.lower().startswith('magnet:?'): raise Bad('Це не магнет')
    pick, paused, out = idx(b.get('files')), bool(b.get('paused')), {}
    with trerr():
        free = free_bytes(); low = free is not None and free < LOW_DISK
        t = CLIENT.tr.add(m, download_dir=CLIENT.dl, paused=low)
        if low and not t['duplicate']: out['warning'] = 'Менше 10 ГБ вільно - поставив на паузу'
        if not low and not t['duplicate'] and (paused or pick):
            fl = wait_files(t['id']); want = [f['index'] for f in fl if f['index'] in (pick or [])]
            if want: CLIENT.tr.set_files(t['id'], wanted=want, unwanted=[f['index'] for f in fl if f['index'] not in want])
            if not fl: out['warning'] = 'Метадані ще не прийшли - торент на паузі; «Продовжити» отримає список файлів'
            elif pick and not want: out['warning'] = 'Немає файлів з такими номерами - торент на паузі'
            stopped = bool(paused or (pick and not want))
            if stopped: CLIENT.tr.stop([t['id']])
            row = settle(t['id'], stopped)
            if row: t['name'] = row[0]['name']
    out.update(id='tr:%d' % t['id'], hash=t['hash'], name=t['name'] or b.get('title') or '', duplicate=t['duplicate'])
    return out


def engine_remove(h, files):
    """tv:<hash> -> the TV Cast engine's own /remove (files=1 deletes the data too)."""
    if not ENGINE: raise Bad('На цьому сервері немає рушія ТВ', 404)
    req = urllib.request.Request(ENGINE + '/remove?hash=%s&files=%d' % (h, 1 if files else 0), data=b'', method='POST')
    try: urllib.request.urlopen(req, timeout=10).close()
    except urllib.error.HTTPError as e:
        if e.code == 404: raise Bad('Немає такого торента на рушії ТВ', 404) from None
        raise Bad('Рушій ТВ: HTTP %s' % e.code, 502) from None
    except OSError: raise Bad('Рушій ТВ не відповідає', 502) from None


def control(tid, b):
    """POST /api/torrents/<id> {action: pause|resume|remove|remove_data|keep|files|priority, wanted?, unwanted?, high?, normal?, low?}.
    tr:<n> is a Transmission torrent; tv:<hash> lives on the TV Cast engine, which here only supports keep and remove."""
    a, (kind, ref) = b.get('action'), parse_id(tid)
    if a not in ('pause', 'resume', 'remove', 'remove_data', 'keep', 'files', 'priority'): raise Bad('Невідома дія: ' + str(a)[:30])
    out = {'ok': True, 'id': tid, 'action': a}
    if kind == 'tv':
        if a == 'keep':
            with trerr():
                try: out['torrent'] = CLIENT.keep(ref)
                except ValueError as e: raise Bad(str(e), 404) from None
        elif a in ('remove', 'remove_data'): engine_remove(ref, a == 'remove_data')
        else: raise Bad('Рушій ТВ цього не вміє - натисніть «Залишити собі»')
        return out
    if a == 'keep': raise Bad('Це вже торент Transmission')
    sets = {k: idx(b.get(k)) for k in ('wanted', 'unwanted', 'high', 'normal', 'low')}
    with trerr():
        if a == 'pause': CLIENT.tr.stop([ref]); settle(ref, True)   # so that a resume right after it is not lost
        elif a == 'resume': CLIENT.tr.start([ref])
        elif a in ('remove', 'remove_data'): CLIENT.tr.remove([ref], delete_data=a == 'remove_data')
        else: CLIENT.tr.set_files(ref, **sets)
    return out


def torrent_files(tid):
    kind, ref = parse_id(tid)
    if kind == 'tv': raise Bad('Файли видно лише в торентів Transmission - для рушія ТВ натисніть «Залишити собі»')
    with trerr():
        try: return CLIENT.tr.files(ref)
        except IndexError: raise Bad('Немає такого торента', 404) from None


ORDER = {'downloading': 0, 'checking': 1, 'queued': 2, 'paused': 3, 'error': 0, 'seeding': 4, 'done': 5}


def torrent_list():   # active first, so a new download is not lost under finished ones
    with trerr(): return sorted(CLIENT.list(), key=lambda r: ORDER.get(r['state'], 6))


def downloads():
    """The old /api/downloads shape ({free bytes, folder, torrents}) that the phone page, the Mac panel and the MCP tool read."""
    with trerr(): rows = CLIENT.list(); free = free_bytes()
    return {'free': free, 'folder': CFG['download_dir'],
            'torrents': [dict(r, done=r['progress'] >= 1, paused=r['state'] == 'paused') for r in rows]}


# API name, Transmission setting, its on/off switch, type. 0 = no limit, same as in config.json.
LIMITS = (('speed_down', 'speed-limit-down', 'speed-limit-down-enabled', int), ('speed_up', 'speed-limit-up', 'speed-limit-up-enabled', int),
          ('ratio', 'seedRatioLimit', 'seedRatioLimited', float), ('idle_min', 'idle-seeding-limit', 'idle-seeding-limit-enabled', int))


def client_get():
    with trerr(): s = CLIENT.tr.session(); free = free_bytes()
    out = {'alt_speed': bool(s.get('alt-speed-enabled'))}
    for k, key, flag, typ in LIMITS: out[k] = typ(s.get(key) or 0) if s.get(flag) else 0
    out['free_gb'] = None if free is None else round(free / 2 ** 30, 1)
    return out


def client_set(b):
    kw = {}
    if b.get('alt_speed') is not None:
        if not isinstance(b['alt_speed'], bool): raise Bad('«alt_speed» - true або false')
        kw['alt-speed-enabled'] = b['alt_speed']
    for k, key, flag, typ in LIMITS:
        if b.get(k) is None: continue
        try: v = typ(b[k])
        except (TypeError, ValueError): raise Bad('«%s» - число' % k) from None
        if not 0 <= v < 1e9: raise Bad('«%s» - число від 0 (0 = без ліміту)' % k)
        kw[key], kw[flag] = v, v > 0
    if kw:
        with trerr(): CLIENT.tr.set_session(**kw)
    return client_get()


def server():
    """What this server can do, for the UI: the TV button needs a core here or a peer that has one."""
    return {'name': CFG['name'], 'public_url': CFG['public_url'], 'tv': bool(CORE or tv_peer()), 'peers': CFG['peers'],
            'vpn_sources': [s for s, v in SOURCES.items() if '(VPN)' in v[1]]}


def recent():
    with jlock: js = sorted(jobs.values(), key=lambda j: -j['created'])[:30]
    return [summary(j) for j in js]


def sources():
    now = time.time()
    return [{'id': s, 'label': v[0], 'covers': v[1], 'default': s in DEFAULT, 'cooldown': max(0, round(GAP - (now - health[s]['last']), 1)),
             **{k: health[s][k] for k in ('ok', 'ms', 'err', 'n')}, 'ago': round(now - health[s]['last']) if health[s]['last'] else None}
            for s, v in SOURCES.items()]


# What the MCP connector (mcp.py) may call: the same functions as the phone and the Mac panel use. add, control and server
# are the code behind /api/torrents/add, /api/torrents/<id> and /api/server; configure() adds `client` and `link`.
SVC = {'create': create, 'act': act, 'downloads': downloads, 'sources': sources, 'recent': recent,
       'add': add, 'control': control, 'server': server}


def configure(path=None):
    """(Re)read config.json - or the file named by SEARCHD_CONFIG - and rebuild the client. Runs once when the module is
    imported; the tests call it with a temp config. Nothing here opens a port."""
    global CFG, PORT, CORE, ENGINE, CLIENT
    CFG = hostcfg.load(path or os.environ.get('SEARCHD_CONFIG'))
    PORT, CORE, ENGINE = CFG['port'], CFG['core'], CFG['engine']
    CLIENT = torrents.Client(CFG)
    SVC.update(client=CLIENT, link=CFG['public_url'])
    DEFAULT[:] = BASE_DEFAULT
    if CORE:   # the core on this host asks jac.red, RuTracker, The Pirate Bay and Knaben once, with one filter: here they are one source
        DEFAULT[:] = ['core'] + [s for s in BASE_DEFAULT if s not in CORE_COVERS]
        return


configure()


class H(BaseHTTPRequestHandler):
    def remote_access(self):
        return True

    def send(self, obj, code=200, ctype='application/json; charset=utf-8'):
        body = obj if isinstance(obj, bytes) else json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(code); self.send_header('Content-Type', ctype); self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'no-store'); self.send_header('Access-Control-Allow-Origin', '*'); self.end_headers(); self.wfile.write(body)

    def do_OPTIONS(self):
        self.send_response(204); self.send_header('Access-Control-Allow-Origin', '*')
        self.send_header('Access-Control-Allow-Headers', 'Content-Type'); self.end_headers()

    def fail(self, e):   # Bad carries its own HTTP code; anything unexpected is a 502 with its text
        self.send({'error': str(e)[:300]}, e.code if isinstance(e, Bad) else 502)

    def do_GET(self):
        if not self.remote_access(): return
        p = self.path.split('?')[0]
        try:
            if p in ('/', '/search', '/index.html'):
                return self.send(open(os.path.join(HERE, 'search.html'), 'rb').read(), ctype='text/html; charset=utf-8')
            if p == '/api/jobs': return self.send(recent())
            if p.startswith('/api/jobs/'):
                j = jobs.get(p.rsplit('/', 1)[1]); return self.send(j) if j else self.send({'error': 'Немає такого пошуку'}, 404)
            if p == '/api/sources': return self.send(sources())
            if p == '/mcp': return self.send({'error': 'POST JSON-RPC here (MCP streamable HTTP, no SSE stream)'}, 405)
            if p == '/api/downloads': return self.send(downloads())
            if p == '/api/server': return self.send(server())
            if p == '/api/torrents': return self.send(torrent_list())
            if p == '/api/client': return self.send(client_get())
            m = re.fullmatch(r'/api/torrents/([^/]+)/files', p)
            if m: return self.send(torrent_files(unquote(m.group(1))))
            self.send({'error': 'not found'}, 404)
        except Exception as e: self.fail(e)

    def do_POST(self):
        if not self.remote_access(): return
        p = self.path.split('?')[0]
        try:
            try: b = json.loads(self.rfile.read(int(self.headers.get('Content-Length') or 0)) or b'{}')
            except ValueError: raise Bad('Некоректний JSON') from None
            if p != '/mcp' and not isinstance(b, dict): raise Bad('Очікую JSON-обʼєкт')
            if p == '/api/jobs': return self.send(create(b))
            if p == '/api/act': return self.send(act(b))
            if p == '/api/torrents/add': return self.send(add(b))
            if p == '/api/client': return self.send(client_set(b))
            m = re.fullmatch(r'/api/torrents/([^/]+)', p)
            if m: return self.send(control(unquote(m.group(1)), b))
            if p == '/mcp':
                out = [r for r in (mcp.handle(x, SVC) for x in (b if isinstance(b, list) else [b])) if r]
                if not out: self.send_response(202); self.send_header('Content-Length', '0'); self.end_headers(); return
                return self.send(out if isinstance(b, list) else out[0])
            self.send({'error': 'not found'}, 404)
        except Exception as e: self.fail(e)

    def log_message(self, *a): pass


if __name__ == '__main__':
    load()
    for j in jobs.values():
        if j['state'] == 'run': j['state'] = 'done'   # interrupted by a restart
    ThreadingHTTPServer(('127.0.0.1', PORT), H).serve_forever()

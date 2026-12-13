# tests/test_core.py
"""Exercise the optional compatible-core search path with loopback fixtures."""
import atexit, json, os, shutil, sys, tempfile, threading, unittest, urllib.error
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
SEARCH = os.path.dirname(HERE)
sys.path.insert(0, SEARCH)

TMP = tempfile.mkdtemp(prefix='searchd-core-test-')
atexit.register(shutil.rmtree, TMP, True)
BOOT = os.path.join(TMP, 'boot.json')
with open(BOOT, 'w') as f: json.dump({'name': 'Boot', 'transmission': {'rpc': 'http://127.0.0.1:1/transmission/rpc'}}, f)
os.environ.setdefault('SEARCHD_CONFIG', BOOT)
import searchd   # noqa: E402

MENTALIST = [  # what the core answers for «Менталіст»: rows of its own shape (kino/torrents), already vetted by its filter
    {'title': 'Менталіст (Сезони 1-7) / The Mentalist (Seasons 1-7) (2008-2015) BDRip/WEB-DL 720p/1080p Ukr/Eng', 'quality': 1080, 'hdr': False, 'size': '86.40 GB',
     'seeds': 39, 'peers': 4, 'tracker': 'toloka', 'seasons': [1, 2, 3, 4, 5, 6, 7], 'voices': ['Ukr'], 'index': 'jacred',
     'magnet': 'magnet:?xt=urn:btih:AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA&dn=x', 'hash': 'A' * 40, 'url': 'https://toloka.to/t1'},
    {'title': 'Менталист / The Mentalist / Сезон: 4 / Серии: 1-24 (24) [2011-2012, WEB-DL 720p]', 'quality': 720, 'size': '30.00 GB', 'seeds': 12, 'peers': 1,
     'tracker': 'rutracker', 'seasons': [4], 'index': 'rutracker', 'topic': '4321'},
]


class FakeCore:
    """The core's phone API, as far as searchd uses it. .seen = [(path, body)]."""
    def __init__(self, torrents=None, names=None, magnet=None):
        self.seen, me = [], self
        self.torrents, self.names, self.magnet = torrents, names, magnet

        class Hd(BaseHTTPRequestHandler):
            def reply(self, code, obj):
                out = json.dumps(obj).encode()
                self.send_response(code); self.send_header('Content-Length', str(len(out))); self.end_headers(); self.wfile.write(out)

            def do_GET(self):
                me.seen.append((self.path, None))
                if self.path == '/api/state':
                    return self.reply(200, {'kino': {'sources': [{'id': 'torrents', 'parts': [
                        {'id': 'rutracker', 'label': 'RuTracker', 'state': 'check', 'why': 'не залогінено в browser session на core host'},
                        {'id': 'jacred', 'label': 'jac.red', 'state': 'ok', 'why': '', 'n': 11}]}], 'rutracker': {'login': 'out'}}})
                self.reply(404, {})

            def do_POST(self):
                n = int(self.headers.get('Content-Length') or 0)
                body = json.loads(self.rfile.read(n) or b'{}')
                me.seen.append((self.path, body))
                if self.path in ('/api/kino/torrents', '/api/kino/torrents/any'): return self.reply(*me.torrents(self.path, body))
                if self.path == '/api/kino/names': return self.reply(*me.names(body))
                if self.path == '/api/kino/rt/magnet': return self.reply(*me.magnet(body))
                self.reply(404, {})

            def log_message(self, *a): pass
        self.srv = ThreadingHTTPServer(('127.0.0.1', 0), Hd)
        self.url = 'http://127.0.0.1:%d' % self.srv.server_port
        threading.Thread(target=self.srv.serve_forever, kwargs={'poll_interval': 0.01}, daemon=True).start()

    def close(self): self.srv.shutdown(); self.srv.server_close()


def fits_mentalist(body):   # a stand-in for the core's rule: only titles that hold «mentalist» fit
    return 200, {'fits': ['mentalist' in t.lower() for t in body['titles']]}


class OneSearch(unittest.TestCase):
    def setUp(self):
        self.old_state = searchd.STATE
        searchd.STATE = os.path.join(TMP, 'jobs.json')        # never the real job history
        self.addCleanup(setattr, searchd, 'STATE', self.old_state)
        self.old_gap = searchd.GAP
        searchd.GAP = 0
        self.addCleanup(setattr, searchd, 'GAP', self.old_gap)
        searchd.cache.clear()
        self.addCleanup(searchd.configure, BOOT)

    def with_core(self, **kw):
        core = FakeCore(**kw); self.addCleanup(core.close)
        cfg = os.path.join(TMP, 'core-%d.json' % id(core))
        with open(cfg, 'w') as f: json.dump({'name': 'Test', 'core': core.url, 'transmission': {'rpc': 'http://127.0.0.1:1/transmission/rpc'}}, f)
        searchd.configure(cfg)
        return core

    def own(self, rows):   # a source only searchd has
        searchd.SOURCES['fake'] = ('Fake', 'test rows', lambda j: rows)
        searchd.gates['fake'] = threading.Lock(); searchd.health['fake'] = {'last': 0.0, 'ms': None, 'ok': None, 'err': '', 'n': None}
        def drop():
            for d in (searchd.SOURCES, searchd.gates, searchd.health): d.pop('fake', None)
        self.addCleanup(drop)

    def row(self, title, seeds=5):
        return searchd.tsearch.row(title, 3 * 2 ** 30, seeds, 1, 'fake', 'magnet:?xt=urn:btih:%s&dn=x' % (format(abs(hash(title)), 'x') + 'b' * 40)[:40])

    def test_core_replaces_the_four_sources_on_a_host_with_a_core(self):
        self.with_core(torrents=lambda p, b: (200, MENTALIST), names=fits_mentalist)
        self.assertEqual(searchd.DEFAULT[0], 'core')
        for s in searchd.CORE_COVERS: self.assertNotIn(s, searchd.DEFAULT)
        job = searchd.create({'q': 'Менталіст', 'orig': 'The Mentalist', 'film': True, 'sources': ['jacred', 'rutracker', 'apibay', 'knaben'], 'wait': True})
        self.assertEqual(list(job['sources']), ['core'], 'the four asked here are one source: the core')

    def test_a_film_asks_the_core_with_its_names_and_free_text_asks_the_other_route(self):
        core = self.with_core(torrents=lambda p, b: (200, MENTALIST), names=fits_mentalist)
        searchd.create({'q': 'Менталіст', 'orig': 'The Mentalist', 'imdb': 'tt1196946', 'film': True, 'sources': ['jacred'], 'wait': True})
        path, body = next(s for s in core.seen if s[0].startswith('/api/kino/torrents'))
        self.assertEqual((path, body['title'], body['original'], body['imdb']), ('/api/kino/torrents', 'Менталіст', 'The Mentalist', 'tt1196946'))
        searchd.cache.clear()
        searchd.create({'q': 'pink floyd flac', 'sources': ['jacred'], 'wait': True})
        self.assertIn('/api/kino/torrents/any', [s[0] for s in core.seen], 'free text is the core\'s loose search')

    def test_the_cores_rows_arrive_with_their_toloka_and_their_seasons(self):
        self.with_core(torrents=lambda p, b: (200, MENTALIST), names=fits_mentalist)
        job = searchd.create({'q': 'Менталіст', 'orig': 'The Mentalist', 'film': True, 'sources': ['jacred'], 'wait': True})
        toloka = [r for r in job['items'] if r['tracker'] == 'toloka']
        self.assertEqual(len(toloka), 1, 'Toloka is in the list')
        self.assertEqual((toloka[0]['quality'], toloka[0]['seasons'], toloka[0]['size_gb'], toloka[0]['seeds']), (1080, [1, 2, 3, 4, 5, 6, 7], 86.4, 39))
        rt = [r for r in job['items'] if r.get('topic') == '4321']
        self.assertEqual(len(rt), 1, 'a RuTracker row with a topic and no magnet is kept for the user\'s press')
        self.assertTrue(all(r.get('vetted') for r in job['items']))

    def test_rows_of_searchds_own_sources_go_through_the_cores_rule(self):
        core = self.with_core(torrents=lambda p, b: (200, MENTALIST), names=fits_mentalist)
        self.own([self.row('The.Mentalist.S04.1080p.WEB-DL'), self.row("Angel's Friends S01 1080p")])
        job = searchd.create({'q': 'Менталіст', 'orig': 'The Mentalist', 'film': True, 'sources': ['jacred', 'fake'], 'wait': True})
        titles = [r['title'] for r in job['items']]
        self.assertIn('The.Mentalist.S04.1080p.WEB-DL', titles)
        self.assertNotIn("Angel's Friends S01 1080p", titles, 'the core\'s rule, not searchd\'s prefix test')
        self.assertIn('/api/kino/names', [s[0] for s in core.seen])

    def test_a_core_that_cannot_be_asked_for_the_rule_leaves_searchds_own_name_test(self):
        self.with_core(torrents=lambda p, b: (200, MENTALIST), names=lambda b: (500, {}))
        self.own([self.row('The.Mentalist.S04.1080p.WEB-DL'), self.row("Angel's Friends S01 1080p")])
        job = searchd.create({'q': 'The Mentalist', 'orig': 'The Mentalist', 'film': True, 'sources': ['jacred', 'fake'], 'wait': True})
        titles = [r['title'] for r in job['items']]
        self.assertIn('The.Mentalist.S04.1080p.WEB-DL', titles)
        self.assertNotIn("Angel's Friends S01 1080p", titles)

    def test_an_index_that_refuses_is_an_error_with_its_reason_not_zero(self):
        reason = 'Індекси торентів не відповіли - це не «0 роздач». jac.red: HTTP 403; RuTracker: не залогінено в browser session на core host'
        self.with_core(torrents=lambda p, b: (200, {'error': reason, 'sources': []}), names=fits_mentalist)
        self.own([self.row('The.Mentalist.S04.1080p.WEB-DL')])
        job = searchd.create({'q': 'The Mentalist', 'orig': 'The Mentalist', 'film': True, 'sources': ['jacred', 'fake'], 'wait': True})
        core = job['sources']['core']
        self.assertEqual(core['state'], 'err')
        self.assertIn('не «0 роздач»', core['err'])
        self.assertEqual([r['title'] for r in job['items']], ['The.Mentalist.S04.1080p.WEB-DL'], 'the other sources still answer')

    def test_the_job_shows_which_index_said_what(self):
        self.with_core(torrents=lambda p, b: (200, MENTALIST), names=fits_mentalist)
        job = searchd.create({'q': 'Менталіст', 'orig': 'The Mentalist', 'film': True, 'sources': ['jacred'], 'wait': True})
        parts = {p['id']: p for p in job['sources']['core'].get('parts', [])}
        self.assertEqual(parts['rutracker']['state'], 'check')
        self.assertIn('не залогінено', parts['rutracker']['why'])

    def test_a_host_without_a_core_asks_the_four_itself(self):
        searchd.configure(BOOT)
        self.assertIsNone(searchd.CORE)
        self.assertNotIn('core', searchd.DEFAULT)
        self.assertIn('jacred', searchd.DEFAULT)
        calls = []
        old = searchd.SOURCES['jacred']
        searchd.SOURCES['jacred'] = ('jac.red', 'x', lambda j: calls.append(j['q']) or [])
        self.addCleanup(searchd.SOURCES.__setitem__, 'jacred', old)
        job = searchd.create({'q': 'Менталіст', 'sources': ['jacred', 'core'], 'wait': True})
        self.assertEqual(list(job['sources']), ['jacred'], 'no core here: the core source is dropped, jacred is asked')
        self.assertEqual(calls, ['Менталіст'])

    def test_a_topic_magnet_is_the_cores(self):
        core = self.with_core(magnet=lambda b: (200, {'magnet': 'magnet:?xt=urn:btih:BBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBB'}))
        self.assertEqual(searchd.magnet_of({'topic': '4321'}), 'magnet:?xt=urn:btih:BBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBB')
        self.assertEqual(core.seen[-1], ('/api/kino/rt/magnet', {'topic': '4321'}))

    def test_a_topic_without_a_magnet_says_why(self):
        self.with_core(magnet=lambda b: (200, {'error': 'RuTracker: не залогінено в browser session на core host - магніт цієї роздачі зараз не взяти', 'rutracker': {'login': 'out'}}))
        with self.assertRaises(searchd.Bad) as cm: searchd.magnet_of({'topic': '4321'})
        self.assertIn('не залогінено', str(cm.exception))
        self.assertEqual(cm.exception.code, 502)


if __name__ == '__main__': unittest.main()

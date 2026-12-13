"""Local optional integrations for tinySearch.

No host configuration is bundled. Defaults keep services on loopback and disable optional engines.
An operator may create config.json or set SEARCHD_CONFIG to a private local file.
"""
import copy, json, os

HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULTS = {
    'name': 'tinySearch', 'port': 8896, 'public_url': '', 'download_dir': os.path.expanduser('~/Downloads/Torrent'),
    'incomplete_dir': '', 'engine': None, 'core': None, 'peers': [],
    'transmission': {'rpc': 'http://127.0.0.1:9091/transmission/rpc', 'user': '', 'password': '',
                     'speed_down': 0, 'speed_up': 2000, 'alt_down': 3000, 'alt_up': 300, 'ratio': 1.0, 'idle_min': 60, 'queue': 3},
}


def load(path=None):
    path = path or os.path.join(HERE, 'config.json')
    try:
        with open(path) as f: user = json.load(f)
    except (OSError, ValueError): user = {}
    if not isinstance(user, dict): user = {}
    c = copy.deepcopy(DEFAULTS); c.update({k: v for k, v in user.items() if k != 'transmission'})
    c['transmission'].update(user.get('transmission') or {})
    for k in ('download_dir', 'incomplete_dir'):   # Transmission does not expand "~"
        if isinstance(c[k], str): c[k] = os.path.expanduser(c[k])
    return c

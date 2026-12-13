#!/usr/bin/env python3
"""Compile the native client and exercise its API against a loopback fixture."""
import json
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
import subprocess
import tempfile
import threading

ROOT = Path(__file__).resolve().parents[1]

class FixtureHandler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        pass

    def send_json(self, code, payload):
        body = json.dumps(payload).encode()
        self.send_response(code)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path == '/api/server':
            self.send_json(200, {'name': 'fixture-node', 'public_url': '', 'tv': False, 'peers': []})
        elif self.path == '/api/torrents':
            self.send_json(200, [{'id': 'tr:12', 'engine': 'transmission', 'hash': 'a' * 40,
                'name': 'Field Recordings · Forest', 'state': 'downloading', 'size': 742000000,
                'progress': 0.64, 'down': 4200000, 'up': 310000, 'eta': 82, 'ratio': 0.4}])
        elif self.path == '/api/client':
            self.send_json(200, {'alt_speed': False, 'free_gb': 128.4})
        elif self.path in ('/api/sources', '/api/jobs'):
            self.send_json(200, [])
        elif self.path == '/api/torrents/tr%3A12/files':
            self.send_json(200, [{'index': 0, 'name': 'recording.flac', 'size': 740000000,
                                  'done': 473600000, 'wanted': True}])
        elif self.path == '/api/torrents/tr%3A999999/files':
            self.send_json(404, {'error': 'Немає такого торента'})
        else:
            self.send_json(404, {'error': 'not found'})

    def do_POST(self):
        length = int(self.headers.get('Content-Length', '0'))
        data = json.loads(self.rfile.read(length) or b'{}')
        if self.path == '/api/client':
            self.send_json(200, {'alt_speed': bool(data.get('alt_speed')), 'free_gb': 128.4})
        elif self.path == '/api/torrents/tr%3A999999':
            self.send_json(200, {'ok': True})
        elif self.path.startswith('/api/torrents/tv%3A'):
            if data.get('action') == 'keep':
                self.send_json(404, {'error': 'Немає такого торента на рушії ТВ'})
            elif data.get('action') == 'pause':
                self.send_json(400, {'error': 'Рушій ТВ цього не вміє'})
            else:
                self.send_json(200, {'ok': True})
        else:
            self.send_json(200, {'ok': True})

with tempfile.TemporaryDirectory(prefix='tinysearch-demo-') as tmp:
    binary = Path(tmp) / 'tiny-search-check'
    subprocess.run(['swiftc', '-parse-as-library', str(ROOT / 'mac' / 'TinySearch.swift'), '-o', str(binary)], check=True)
    server = HTTPServer(('127.0.0.1', 0), FixtureHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        base = f'http://127.0.0.1:{server.server_port}/api/'
        result = subprocess.run([str(binary), '--api', base, '--selftest'], text=True, capture_output=True, timeout=20)
        print(result.stdout, end='')
        if result.stderr:
            print(result.stderr, end='')
        raise SystemExit(result.returncode)
    finally:
        server.shutdown()
        server.server_close()

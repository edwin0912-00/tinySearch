# tinySearch

A macOS menu bar app and local search service for finding releases and managing transfers through a compatible Transmission server.

<p align="center">
  <img src="demo/queue.png" width="430" alt="tinySearch download queue with synthetic sample items"><br>
  <sub>Real tinySearch queue capture with synthetic sample values.</sub>
</p>

[See the offline client check](demo/selftest-output.png) · The queue animation is `demo/queue-motion.html`; open it locally in a browser, because GitHub shows HTML files as source.

## Use it for

- Search by title and review grouped results, quality, audio, subtitles and size.
- Check transfer progress, pause or resume items, choose files, and manage speed limits.
- Use 2 clients (`mac/TinySearch.swift` and `search.html`), the local JSON API (`searchd.py`), or 9 MCP tools (`mcp.py`) against one service.

## Build and run

Requires macOS 14 or newer and Xcode command line tools for the native app. Python 3.9+ runs the service; Transmission is optional until transfer management is used.

```sh
python3 searchd.py
```

The service binds to `127.0.0.1:8896`. Open `http://127.0.0.1:8896/` for the web UI. On a fresh preference store, the Mac app defaults to the same local API.

Build the Mac client with Swift Package Manager:

```sh
cd mac
swift build -c release
```

Or create a local `.app` bundle with `./build.sh`. Installation is explicit: `./build.sh --install`.

## Checks

```sh
python3 -m unittest discover -s tests
python3 -m py_compile searchd.py mcp.py hostcfg.py tsearch.py group.py picker.py torrents.py trclient.py
python3 demo/check.py
```

The test suite runs 111 tests across 8 files in `tests/` using synthetic fixtures and loopback only; it does not contact search providers or a transfer engine. `demo/check.py` compiles `mac/TinySearch.swift` and runs `--selftest` against a loopback fixture, checking only the queue and client API and not search.

## Not included / Not verified

- Live provider parsers in `tsearch.py` have no automated live verification.
- Real Transmission, optional external core, and TV engine integrations are not tested in the offline suite.
- The user interface in `mac/TinySearch.swift` and `search.html` is in Ukrainian.

## Credits and permissions

tinySearch is maintained by tinyApps. The native client uses Apple SwiftUI and AppKit; the service uses the Python standard library. The diagnostic image is from the isolated fixture check.

The app has no camera, microphone, contacts, or location features. The Mac client uses the clipboard to copy a selected magnet or add one already copied. When you submit a search, the service sends that query to the selected public indexes. If you connect a compatible transfer service, it can read and change that service's queue and download files. This is a free client for home use only, on a non-commercial basis. P2P transfers may upload pieces to other peers; use them only for content you are permitted to share. See [source adapters and terms](docs/SOURCES.md) for the complete index and tracker list.

The package contains no host configuration, credentials, history, transfer database, or bundled Transmission binary. Optional host integrations are disabled by default.

## Authorship and rights

Original project code by [Edwin Novak](https://github.com/edwin0912-00). Publication grants no additional license to reuse, modify or redistribute this work. Existing licenses, contributor rights and third-party notices remain in effect.

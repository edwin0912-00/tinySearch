# tinySearch

A macOS menu bar app and local search service for finding releases and managing transfers through a compatible Transmission server.

<p align="center"><img src="demo/queue.png" width="430" alt="tinySearch download queue with synthetic sample items"></p>

[See the small queue animation](demo/queue-motion.html) · [See the offline client check](demo/selftest-output.png)

## Use it for

- Search by title and review grouped results, quality, audio, subtitles and size.
- Check transfer progress, pause or resume items, choose files, and manage speed limits.
- Use the web page, macOS menu bar client, or the local JSON API against one service.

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
python3 -m py_compile searchd.py mcp.py hostcfg.py tsearch.py
```

All service tests use synthetic fixtures and loopback only. They do not contact search providers or a transfer engine.

## Credits and permissions

tinySearch is maintained by tinyApps. The native client uses Apple SwiftUI and AppKit; the service uses the Python standard library. The included queue screenshot is a real tinySearch capture with synthetic sample values; the diagnostic image is from the isolated fixture check.

The app has no camera, microphone, contacts, or location features. The Mac client uses the clipboard to copy a selected magnet or add one already copied. When you submit a search, the service sends that query to the selected public indexes. If you connect a compatible transfer service, it can read and change that service's queue and download files. This is a free client for home use only, on a non-commercial basis. P2P transfers may upload pieces to other peers; use them only for content you are permitted to share. See [source adapters and terms](docs/SOURCES.md) for the complete index and tracker list.

The package contains no host configuration, credentials, history, transfer database, or bundled Transmission binary. Optional host integrations are disabled by default.

## Authorship and rights

Original project code by [Edwin Novak](https://github.com/edwin0912-00). Publication grants no additional license to reuse, modify or redistribute this work. Existing licenses, contributor rights and third-party notices remain in effect.

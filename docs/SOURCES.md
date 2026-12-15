# Source adapters and P2P use

## Home-use terms

TinySearch is a free client for home use only, on a non-commercial basis. A search sends the query to the selected external indexes. P2P transfers can upload pieces to other peers while downloading. Use the service only with material you are allowed to access and share.

This notice does not grant a license or change existing contributor rights, component licenses, or third-party notices.

## Public index adapters

The service can query these public indexes. Requests are made only when a source is selected for a search. Eight are enabled in the service default: jac.red, apibay, torrents-csv, Knaben, TheRARBG, LimeTorrents, Nyaa, and AudioBookBay. EZTV, YTS, rutor, and BT4G are optional sources. Availability and terms are controlled by each source.

| Adapter | Source host | Coverage | Default in service |
| --- | --- | --- | --- |
| jacred | jac.red | Aggregated release catalog | Yes |
| apibay | apibay.org | apibay.org catalog API | Yes |
| knaben | api.knaben.org | Aggregated P2P search | Yes |
| torrentscsv | torrents-csv.com | DHT-backed index API | Yes |
| eztv | eztvx.to | Series search by IMDb identifier | No |
| therarbg | therarbg.to | Films, series, books, games, and software | Yes |
| audiobookbay | audiobookbay.lu | Audiobooks | Yes |
| nyaa | nyaa.si | Anime, manga, books, and music | Yes |
| limetorrents | limetorrents.fun | Games, software, films, and music | Yes |
| yts | yts.gg | Films | No |
| rutor | rutor.info | Films, music, software, and books | No |
| bt4g | bt4gprx.com | DHT search | No |

## Tracker addresses

Magnets composed by the adapters may include these UDP announce trackers:

- tracker.opentrackr.org:1337
- open.stealth.si:80

Provider-supplied magnets can contain additional trackers.

## Optional external APIs

- **Configured catalog and playback service (`core`, `engine`, `peers` in `config.json`)**: Disabled by default (`null` / `[]` in `hostcfg.py`). When configured, `searchd.py` and `tsearch.py` forward optional catalog search (`/api/kino/torrents`, `/api/kino/names`, `/api/kino/rt/magnet`), playback/inbox actions (`/api/kino/torrent/use`, `/api/kino/inbox`), or stream-engine calls (`engine`) to that external service API.
- **Title translation helper (`translate` in `tsearch.py`)**: Queries `https://api.mymemory.translated.net/get` only when called directly; `searchd.py` does not invoke it.

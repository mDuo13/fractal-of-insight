# Fractal of Insight
A Grand Archive TCG tournament analysis site

This site shows information and analysis of Grand Archive tournament results. It uses the Omnidex API, which is beta and subject to change without notice, in a way that is officially unsupported but hopefully OK with Weebs of the Shore.

## Setup & Usage

Fractal is essentially a static site builder that uses locally-cached data from various public sources (Omnidex, Index, & TCGCSV). So after setup, the process is download → run → preview as static HTML site.

After cloning the repo, edit `fractal/config.py` and change the `OUTDIR` to be a path where the ouput should go (e.g. `/srv/http`).

```sh
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
./scrape-index.py
./scrape-tcgprice.py
./main 52777
```

Use `./crawl-omni.py` to iterate through Omnidex IDs looking for events, or pass omni IDs to `./main.py` directly as in the above example. When run with no args, `main.py` builds all previously crawled/saved events (stored in `data/`).

You can start a local dev server to preview the site by going to your configured output directory and running `python -m http.server`. You can of course use something more powerful like Apache HTTPD, Nginx, etc.

### Interactive Usage

When you have the necessary data downloaded, you can do interactive queries in the Python interpreter. For example, to figure out the median and mean number of players in a store champs:

```
>>> from main import PageBuilder
>>> pb = PageBuilder() # This may take a while to read all the events from the data folder
>>> store_champs = [e for e in pb.events.values() if e.category['shortname'] == 'store-champs']
>>> len(store_champs)
1400
>>> from statistics import mean, median
>>> mean([len(e.players) for e in store_champs])
17.339285714285715
>>> median([len(e.players) for e in store_champs])
15.0
```

## TODO / Planned Features

- add casella and beatrice graphics, archetypes. rename clashing archetypes
- implement song decks
    - reading decklists (API, sideload)
    - displaying decklists (py, js)
    - similarity rating of decks
    - wielder & sideboard point calculations
    - top cards?
    - decklist delta
    - archetype identification??
- update season/format and banlist info

- refine archetype classification
    - use machine-learning clustering to identify archetypes?
    - archetype overlap chart?
    - add advanced elements to name without needing them to be archetypes necessarily
- calculate stats on upsets
- make dynamic sections, i.e. flask app or something, for showing individual events or doing dynamic queries. compile python in browser for archetype detection?
- track invite points/cards, if possible? (might require sideloading number of invites per event)
- sideboard / tech cards prevalence rate (season/format)
- more achievements in general
- improve presentation of price data
    - maybe show average or median price per archetype?
    - add historical price data (timed by major events?)
- maybe make more tables sortable.
- report even more stats in a rolling window or seasonal basis
    - e.g. individual card stats (on card page)
- backfill old store champs
- improve champion pages:
    - seasonal data
- Show timeline of meta (within a season?) w/ major events and archetype share marked
- adjust conversion rate stats to better handle players who qualified but dropped?
- on card pages, show other arts for card
- double-check numbers on rising cards
- add a wielder points section to player profiles
- improve display of About Refracted Events page.
- add an icon & other styles to highlight Refracted events
- improve reliability / resilience to bad/unexpected/missing data
- improve experience / instructions for building with a fresh clone of the repo
- make condensed view of battlechart with top 10-ish archetypes only
- archetype head-to-head analysis: cards more/less prevalent in winning lists?
- track down why some subtypes are showing more plays in battlechart than the parent type
- improve pagination & filtering on players page
    - filter by region
    - jump to start/end/middle?
- improve decklist delta:
    - link back to decklists
    - try to handle topcut decks & other things not in omni (using tts format maybe?)
    - permalink button for current comparison
    - update query params when you run a comparison?
    - collapse controls?
    - better graphics for ⇒?
- switch to dynamic sightings/decklists on more pages (like large events)
- refactor more for API v2 changes:
    - add abstraction layer for stages/rounds/pairings?
    - make official API use more natural and deprecate the old internal v1 format
- make the crawler by default handle big gaps in events (e.g. 60730 through 60758) correctly?
- display archetype price info, broken down by season or format

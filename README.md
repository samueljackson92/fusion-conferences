# Fusion conference dates

This project makes a static website. The website shows the dates and the
abstract deadlines of fusion and plasma-data conferences, past and future.
A scheduled GitHub Action gets the data from the conference websites each week,
builds the site, and deploys it to GitHub Pages.

Conferences in the registry now:

| Key | Conference |
|---|---|
| `sofe` | IEEE Symposium on Fusion Engineering (SOFE) |
| `soft` | Symposium on Fusion Technology (SOFT) |
| `iaea-fec` | IAEA Fusion Energy Conference (FEC) |
| `iaea-ai-fusion` | IAEA Technical Meeting / Workshop on AI for Fusion |
| `iaea-fdpva` | IAEA Technical Meeting on Fusion Data Processing, Validation and Analysis |
| `icddps` | International Conference on Data-Driven Plasma Science (ICDDPS) |
| `aapps-dpp` | AAPPS-DPP Asia-Pacific Conference on Plasma Physics |
| `volda` | Visualizing Offline and Live Data with AI (VOLDA) Workshop |

## Commands

Install [uv](https://docs.astral.sh/uv/). Then use these commands:

```sh
uv sync                      # install
uv run confagg fetch         # get data from all sources, update data/editions.json
uv run confagg build         # make the site in _site/ (no network access)
uv run confagg check         # show the data that needs attention
uv run pytest                # run the tests (no network access)
```

To see the site, run `python -m http.server -d _site` and open
<http://localhost:8000>.

Options:

- `confagg fetch --series soft icddps` gets data for these series only.
- `--today 2027-09-01` simulates a different date. Use it to see what the site
  and the report will show in a future year.
- `confagg -v ...` shows each HTTP request.

## How the data is found

Each series in `conferences.yaml` has one or more **sources**. Each source has
one or more **discovery strategies**. The strategies are independent. If one
strategy stops working (for example, a website moves), the other strategies
continue to work.

1. **Indico** (`type: indico`). Many fusion meetings use Indico
   (conferences.iaea.org, indico.global). The tool uses the public Indico export
   API. It searches the event titles, reads categories, or reads known event
   numbers. The API gives the dates and the location as structured data. The
   abstract deadline comes from the event description or from the "Call for
   abstracts" page.
2. **Web pages** (`type: html`). The tool finds the pages of the editions in
   four ways:
   - **URL templates**: `https://soft{year}.org/` for some years before and after
     today, or `https://{n}.icddps.org/` for edition numbers.
   - **Hub pages**: pages that link to all editions, for example
     `https://www.icddps.org/previous-conferences`.
   - **Known URLs**: a list of edition pages.
   - **Follow-next**: an edition page often links to the next edition. The tool
     follows such links.
3. **Manual data** (`data/overrides.yaml`). Values in this file always win.

The tool reads the dates from a page in this sequence:

1. Structured data: schema.org `Event` JSON-LD, and linked `.ics` files.
2. Text rules. These rules are generic, not specific to one website. The tool
   finds all dates and date ranges in the text. Then it uses the nearest words
   ("abstract", "deadline", "conference", "start", ...) to decide what each date
   is. It also reads linked "Important dates" and "Abstracts" pages.

### Checks

The tool does not publish values that are not possible:

- The event must be 14 days or shorter, and it must start in the expected year.
- The abstract deadline must be before the event, and less than 14 months before it.
- The page must contain the name or the acronym of the series.
- A template URL must contain the year in the page.

### Confidence

Each edition on the site has a badge:

- **confirmed**: from Indico, iCal or JSON-LD, or from `data/overrides.yaml`.
- **parsed**: from the text rules. Make sure that you examine these values on the website.
- **estimated**: no edition is announced yet. The tool calculates the next
  edition from the `cadence` and the dates of the previous editions.

### What happens in future years

- Templates move with the current year, so `soft2028.org` is tried in 2027.
- If no source finds the next edition, the site shows an **estimated** edition.
- `confagg check` writes a report when one of these is true:
  - A series has no confirmed next edition, and the estimated date is less than
    15 months away.
  - An upcoming edition has no abstract deadline.
  - A value changed since the last fetch. Each weekly fetch reads past editions
    again, so this also finds broken extraction rules.
  - A discovery strategy found nothing in 3 or more runs (for example, a dead
    hub page or a URL template that is not used now).
  - A fetch gave a warning.
- The GitHub Action opens (or updates) an issue with the label
  `data-attention` that contains the report. When the data is in order, the
  Action closes the issue.
- Data is never deleted because a website is not available. If no source returns
  an edition, the tool keeps the last good values from `data/editions.json`.

## Add a conference

Add a block to `conferences.yaml`. You do not need to change the code if an
existing source type is applicable.

```yaml
  - key: my-conf                 # unique, used in URLs and in overrides.yaml
    name: My Conference on Fusion
    acronym: MCF                 # case-sensitive
    url: https://my-conf.org/    # home page of the series (optional)
    cadence: annual              # annual | biennial | biennial-odd | biennial-even | irregular
    match:                       # regular expressions; a page must match one of them
      - My Conference on Fusion
    exclude: []                  # regular expressions for false matches
    sources:
      - type: indico
        servers: [https://indico.global]
        search: ["My Conference"]
      - type: html
        templates: ["https://mcf{year}.org/"]
        hubs: ["https://my-conf.org/history"]
        urls: []
```

Options of `type: indico`:

| Option | Meaning |
|---|---|
| `servers` | List of Indico servers. Default: `https://indico.global`. |
| `server` | One server (alternative to `servers`). |
| `search` | Title search terms. |
| `categories` | Category numbers to list. |
| `event_ids` | Known event numbers. |
| `years_back` | History for `categories`, in years. Default: 12. |

Options of `type: html`:

| Option | Meaning |
|---|---|
| `templates` | URL patterns with `{year}`, `{yy}` or `{n}`. |
| `years_back`, `years_ahead` | Years for `{year}` templates. Default: 3 and 2. |
| `numbers` | `[first, last]` edition numbers for `{n}` templates. |
| `hubs` | Pages that link to editions. |
| `urls` | Known edition pages. |
| `follow_next` | Follow links to newer editions. Default: `true`. |

Then do these steps:

1. Run `uv run confagg fetch --series my-conf`.
2. Run `uv run confagg check`.
3. Run `uv run confagg build` and examine the site.

### Add a new source type

Write a function in `src/confagg/sources/`. Use the `@register("name")`
decorator. The function gets the series, its source configuration and a
context. It returns a `SourceResult`. Import the module in
`src/confagg/sources/__init__.py`.

## Correct or add data by hand

Edit `data/overrides.yaml`. Values in this file always win over automatic data.

To give only the URL of a new edition, use this format. The tool reads the
dates from the page:

```yaml
editions:
  - {series: icddps, year: 2028, url: https://9.icddps.org/}
```

To give values directly, use this format:

```yaml
  - series: volda
    year: 2026
    start: 2026-06-10
    end: 2026-06-12
    location: Princeton, NJ, USA
    abstract_deadline: 2026-03-01
    url: https://example.org/volda2026
    ref: https://example.org/announcement   # where the value comes from
```

## Deploy on GitHub Pages

1. Push the repository to GitHub.
2. In **Settings → Pages**, set **Source** to **GitHub Actions**.
3. In **Actions**, run the workflow **Update conference data and deploy site**
   one time by hand.

The workflow runs each Monday. It also runs when you push to `main`. A push
builds and deploys the site, but it does not fetch new data.

## Files

| Path | Content |
|---|---|
| `conferences.yaml` | Registry of the series and their sources. |
| `data/overrides.yaml` | Manual data and seed URLs. |
| `data/editions.json` | Cache of all fetched editions (written by `fetch`). |
| `data/state.json` | Results of the last fetch for each discovery strategy. |
| `src/confagg/dates.py` | Finds dates and date ranges in text. |
| `src/confagg/extract.py` | Reads dates from pages (JSON-LD, iCal, text rules). |
| `src/confagg/sources/` | Source types (`indico`, `html`, manual). |
| `src/confagg/merge.py` | Merges sources field by field. |
| `src/confagg/estimate.py` | Calculates the next expected edition. |
| `src/confagg/check.py` | Writes the report. |
| `templates/`, `static/` | The web page. |

# DSE Terminal

A live monitor for the Dhaka Stock Exchange (DSE). It follows the price of every listed instrument (about 395), shows the stocks you choose as live cards, alerts you when a price meets your conditions, and exports full company reports to CSV or Excel.

**Live site: [dse-stock-monitor.vercel.app](https://dse-stock-monitor.vercel.app)**

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/dashboard-dark.webp">
  <img src="docs/dashboard-light.webp" alt="My Dashboard, with a card for each chosen stock showing its price, daily change and price condition">
</picture>

## Features

| Page | What you can do there |
|---|---|
| **My Dashboard** | Follow any number of stocks as live cards, each with its price, daily change and your own price conditions. |
| **Market Overview** | See advancers and decliners, turnover, volume, top gainers and losers, and the most active stocks. Search every instrument by code, index number or sector; the table filters as you type. |
| **Stock Details** | Study one stock: price and trading figures, day range, performance gauge, and charts of its recorded price and volume. |
| **Watchlists** | Save groups of stocks under a name and load them onto the dashboard. |
| **Bulk Download** | Export the company reports of any selection, or of the whole market, as one file. |
| **Settings** | Set the refresh interval, test the alert sound, and check the state of the data. |

| Market Overview | Bulk Download |
|---|---|
| ![Top gainers, losers and most active stocks above a table filtered by the word bank](docs/market-overview.webp) | ![A finished file of 25 company reports, ready to save, above the list of stocks to tick](docs/bulk-download.webp) |

### Price alerts

A dashboard card can watch several conditions at once: the price rises to a value, falls to a value, enters a band, or leaves a band. When one is met, the site plays a chime, shows a message and flashes the browser tab, whichever page you are on. The bell on each card mutes it.

Alerts work while the site is open in a browser tab.

### Company reports

A report holds every table on the stock's DSE company page, plus two years of daily closing prices, trades and volume. A dashboard card downloads the report of one stock as CSV or Excel. Bulk Download puts many stocks into one file, in one of three formats:

- **CSV data table**: one row per data point, ready for Excel, pandas or other analysis tools.
- **CSV report**: the same data, laid out for reading.
- **Excel workbook**: one sheet per stock.

The file is built in the background, so you can keep using the site. The whole market takes about a minute when DSE responds normally. Stocks you have saved are marked ✓ and left out of the next file.

## How it works

```mermaid
flowchart LR
    browser["Browser"] <--> pages["Pages<br>app.py, ui.py, views/"]
    pages --> monitor["Market monitor<br>market_monitor.py"]
    pages --> reports["Company reports<br>company.py"]
    monitor --> dse["DSE website<br>old.dsebd.org"]
    reports --> dse
    monitor <--> history[("Price history<br>SQLite")]
```

- **Prices.** A single request to DSE returns the price of every instrument. A background thread repeats it every 60 seconds during trading hours (Sunday to Thursday, 10:00 to 14:30 Dhaka time) and every 5 minutes otherwise.
- **History.** During trading hours, the prices of the stocks on your dashboard and watchlists are recorded. This feeds the charts and the hit counters on the cards. Records older than 30 days are deleted.
- **Unusual moves.** Each recorded price is compared with the stock's recent history, using a fixed threshold, a z-score and an isolation forest. Outliers are marked on the card and on Stock Details.

**Built with** Python, Streamlit (pages), pandas, Plotly (charts), scikit-learn, Beautiful Soup and SQLite. Hosted on Vercel.

## Getting started

You need Python 3.12 or newer. No API key or configuration is required.

Get the code:

```bash
git clone https://github.com/SHAYAN-ABRAR/dse-stock-monitor.git
cd dse-stock-monitor
```

Create and activate a virtual environment:

```bash
# Windows
py -m venv .venv
.venv\Scripts\activate

# macOS and Linux
python3 -m venv .venv
source .venv/bin/activate
```

Install the libraries and start the site:

```bash
pip install -r requirements.txt
uvicorn app:app --port 8501
```

Open <http://localhost:8501>. After a code change, the next click on the page uses the new code.

Run the tests, which need no network:

```bash
python -m unittest discover tests
```

## Configuration

Every setting has a default. To change one, set an environment variable, or copy [.env.example](.env.example) to `.env` or [config.json.example](config.json.example) to `config.json`. Environment variables and `.env` win over `config.json`. The refresh interval and the WhatsApp details can also be changed on the site, and those changes win over both.

| Setting | Default | Meaning |
|---|---|---|
| `REFRESH_INTERVAL_SECONDS` | `60` | Seconds between price updates during trading hours (30 or more) |
| `HISTORY_RETENTION_DAYS` | `30` | Days of price history to keep |
| `TRADING_START`, `TRADING_END` | `10:00`, `14:30` | Trading hours, including the post-closing session |
| `TRADING_CONTINUOUS_END` | `14:20` | End of continuous trading, shown on the site |
| `trading_days` | `[6, 0, 1, 2, 3]` | Trading days, where Monday is 0 (`config.json` only) |
| `AI_ENABLED` | `true` | Mark unusual price moves |
| `AI_SPIKE_THRESHOLD_PCT` | `2.0` | Change between two updates, in percent, that counts as a sudden move |
| `REQUEST_TIMEOUT_SECONDS` | `25` | Time allowed for one price request |
| `MAX_RETRIES_PER_SCRAPE` | `3` | Attempts before a price update counts as failed |
| `MARKET_DB_PATH` | `dse_market.db` | Location of the SQLite database |
| `SCRAPE_URL` | DSE latest share price page | Source of the prices |

### WhatsApp messages

The app can send WhatsApp messages through [Twilio](https://www.twilio.com/docs/whatsapp). Enter the account SID, auth token, sender and recipient under **Settings**, or set `TWILIO_ACCOUNT_SID`, `TWILIO_AUTH_TOKEN`, `TWILIO_WHATSAPP_NUMBER` and `RECIPIENT_WHATSAPP_NUMBER`. With the Twilio sandbox, the recipient must first send its `join` message. **Send test WhatsApp message** then checks the connection.

Automatic WhatsApp alerts are currently switched off. They follow the rules created in [views/alerts.py](views/alerts.py), and that page is not in the menu. To switch them on, add it to the list of pages in [ui.py](ui.py).

## Deployment

The site runs on Vercel, and every push to `main` deploys it.

- [app.py](app.py) is the entry point. Vercel ends any connection after 300 seconds on the Hobby plan, so `app.py` renews each page's connection before that. Sessions and running downloads carry on.
- [vercel.json](vercel.json) places the server in Mumbai (`bom1`), close to DSE and its users.
- The project needs the environment variable `VERCEL_SUPPORT_LARGE_FUNCTIONS=1`, because the installed libraries exceed Vercel's standard size limit.
- [requirements.txt](requirements.txt) pins the libraries whose newer versions break the site. The comments there say what to check before raising them.

## Good to know

- **One shared dashboard.** The site has no user accounts. Everyone who opens it sees and can change the same dashboard, watchlists and settings, including the WhatsApp details. Do not enter Twilio keys on a site that is open to the public.
- **Temporary storage on Vercel.** The dashboard, watchlists, settings and price history are cleared when the server goes idle or a new version is deployed. A local copy keeps them.
- **Monitoring needs an open page on Vercel.** The server stops when nobody has the site open.
- **Download marks.** The ✓ marks on Bulk Download last until the page is reloaded.
- **Data source.** Prices and reports come from `old.dsebd.org`, DSE's previous website. If DSE retires it, [market.py](market.py) and [company.py](company.py) must be moved to the new one, `www.dse.com.bd`.

## Project structure

```
app.py               Entry point: serves the site and keeps its connections alive
ui.py                Page setup and menu
views/               One file per page
components/          Cards, charts, search box, alert sound and styles
runtime.py           Sidebar, stock picker and other parts shared by all pages

market.py            Reads the prices of the whole market
market_monitor.py    Background updates, price history and alert rules
market_db.py         SQLite storage
company.py           Company reports and bulk downloads
ai_analyzer.py       Detection of unusual price moves
notifier.py          WhatsApp messages through Twilio
config.py            Settings and their defaults
utils.py             Trading hours, time zone and number formats

certs/               Certificate that DSE's server leaves out, so HTTPS checks stay on
docs/                Pictures used in this file
tests/               Tests for bulk downloads, connections and the page itself
```

`scraper.py`, `scheduler.py` and `database.py` belong to the first version, which watched a single stock. The site no longer uses them.

## Disclaimer

For information only, not financial advice. The figures are shown as DSE publishes them. Please respect DSE's terms of use; the default refresh interval is deliberately gentle.

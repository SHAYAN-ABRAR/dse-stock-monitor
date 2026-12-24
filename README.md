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
| **Market Overview** | See advancers and decliners, turnover, volume, top gainers and losers, and the most active stocks. Search every instrument by code, index number or sector; the table filters as you type. Click a stock to open its details. |
| **Stock Details** | Study one stock: price and trading figures, day range, performance gauge, and charts of its price and volume over up to two years. |
| **Watchlists** | Save groups of stocks under a name, edit them, and add them to the dashboard or show only them. |
| **Bulk Download** | Export the company reports of any selection, or of the whole market, as one file. |
| **Settings** | Set the refresh interval, test the alert sound, enter WhatsApp details, and check the state of the data. |

| Market Overview | Stock Details |
|---|---|
| ![Top gainers, losers and most active stocks above a table filtered by the word bank](docs/market-overview.webp) | ![Trading figures of one stock above a chart of its price over a year](docs/stock-details.webp) |

| Watchlists | Bulk Download |
|---|---|
| ![Two saved watchlists with the price of each stock and buttons to load, add, edit and delete](docs/watchlists.webp) | ![A finished file of 25 company reports, ready to save, above the list of stocks to tick](docs/bulk-download.webp) |

### Saved in your browser

There are no accounts. Everything you choose is saved in your own browser: stocks, price conditions and their counts, watchlists, the ticks and ✓ marks on Bulk Download, theme and settings. It is all there at your next visit, even if the site was updated in between, and no other visitor sees it.

Another browser or device starts empty. Clearing the browser's data for the site deletes what you saved, a private window forgets it when you close it, and Safari deletes it after seven days without a visit.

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
    saved[("What you chose<br>browser storage")] <--> browser["Browser"]
    browser <--> pages["Pages<br>app.py, ui.py, views/"]
    pages --> monitor["Market monitor<br>market_monitor.py"]
    pages --> reports["Company reports and charts<br>company.py"]
    monitor --> dse["DSE website<br>old.dsebd.org"]
    reports --> dse
    monitor <--> history[("Recorded prices<br>SQLite")]
```

- **Prices.** A single request to DSE returns the price of every instrument. A background thread repeats it every 60 seconds during trading hours (Sunday to Thursday, 10:00 to 14:30 Dhaka time) and every 5 minutes otherwise. If DSE still shows the previous day 15 minutes after the opening, the site treats the day as a public holiday.
- **History.** The charts show DSE's own daily figures for the last two years. During trading hours, the site also records the prices of the stocks on your dashboard and watchlists, for a chart of the current day. Records older than 30 days are deleted.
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

Every setting has a default. To change one, set an environment variable, or copy [.env.example](.env.example) to `.env` or [config.json.example](config.json.example) to `config.json`. Environment variables and `.env` win over `config.json`.

| Setting | Default | Meaning |
|---|---|---|
| `REFRESH_INTERVAL_SECONDS` | `60` | Seconds between price updates during trading hours (30 to 600), until a visitor chooses their own on the site |
| `HISTORY_RETENTION_DAYS` | `30` | Days to keep recorded prices |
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

The app can send WhatsApp messages through [Twilio](https://www.twilio.com/docs/whatsapp). Enter the account SID, auth token, sender and recipient under **Settings**. With the Twilio sandbox, the recipient must first send its `join` message. **Send test WhatsApp message** then checks the connection. These details are saved unencrypted in your browser, so enter them only on a device you trust.

Automatic WhatsApp alerts are currently switched off. They follow the rules created in [views/alerts.py](views/alerts.py), and that page is not in the menu. To switch them on, add it to the list of pages in [ui.py](ui.py) and set `TWILIO_ACCOUNT_SID`, `TWILIO_AUTH_TOKEN`, `TWILIO_WHATSAPP_NUMBER` and `RECIPIENT_WHATSAPP_NUMBER` on the server. These rules are kept on the server too, so every visitor can see and change them.

## Deployment

The site runs on Vercel, and every push to `main` deploys it.

- [app.py](app.py) is the entry point. Vercel ends any connection after 300 seconds on the Hobby plan, so `app.py` renews each page's connection before that. Sessions and running downloads carry on.
- [vercel.json](vercel.json) places the server in Mumbai (`bom1`), close to DSE and its users.
- The project needs the environment variable `VERCEL_SUPPORT_LARGE_FUNCTIONS=1`, because the installed libraries exceed Vercel's standard size limit.
- [requirements.txt](requirements.txt) pins the libraries whose newer versions break the site. The comments there say what to check before raising them.

## Good to know

- **Monitoring needs an open page on Vercel.** The server stops when nobody has the site open. Until the next visit no hits are counted and no alerts are given, and the prices recorded for the chart of the current day are lost. A local copy keeps them.
- **Sectors.** DSE's price page does not give them, so they are listed in [sectors.py](sectors.py). A stock that is listed later shows as "Other" until it is added there.
- **Data source.** Prices and reports come from `old.dsebd.org`, DSE's previous website. If DSE retires it, [market.py](market.py) and [company.py](company.py) must be moved to the new one, `www.dse.com.bd`.

## Project structure

```
app.py               Entry point: serves the site and keeps its connections alive
ui.py                Page setup and menu
views/               One file per page
components/          Cards, charts, search box, alert sound, browser storage and styles
runtime.py           Sidebar, stock picker and other parts shared by all pages
user_data.py         What one visitor has chosen, as saved in their browser

market.py            Reads the prices of the whole market
sectors.py           The sector of every instrument
market_monitor.py    Background updates, price history and alert rules
market_db.py         SQLite storage
company.py           Company reports and bulk downloads
ai_analyzer.py       Detection of unusual price moves
notifier.py          WhatsApp messages through Twilio
config.py            Settings and their defaults
utils.py             Trading hours, time zone and number formats

certs/               Certificate that DSE's server leaves out, so HTTPS checks stay on
docs/                Pictures used in this file
preview.jpg          Picture shown with a shared link to the site
tests/               Tests for prices, saved data, bulk downloads, connections and the page itself
```

`scraper.py`, `scheduler.py` and `database.py` belong to the first version, which watched a single stock. The site no longer uses them.

## Disclaimer

This is an unofficial site, not run by the Dhaka Stock Exchange. It is for information only and is not investment advice. The figures are shown as DSE publishes them. Please respect DSE's terms of use; the default refresh interval is deliberately gentle.

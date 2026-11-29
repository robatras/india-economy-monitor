"""
India Economy Monitor
=====================
An auto-refreshing dashboard of six indicators for the Indian economy.

Question it helps answer:
    "Is India's growth holding up while inflation and the rupee stay under control?"

Data retrieval: FRED (Federal Reserve Bank of St. Louis), which redistributes the
series below from their primary sources (Reserve Bank of India, India's Ministry of
Statistics / NSO, the IMF, the OECD, and the Federal Reserve Board) with attribution.
Each chart states its units, frequency, original source, latest observation date, and
any transformation.

Refresh schedule: data are cached for REFRESH_TTL_HOURS and re-fetched automatically on
the next visit after that window (plus a manual "Refresh now" button). The time of the
last successful data refresh is shown separately from each series' latest observation
date.
"""

import datetime as dt
import io

import concurrent.futures
import time

import altair as alt
import pandas as pd
import requests
import streamlit as st

st.set_page_config(page_title="India Economy Monitor", layout="wide")

REFRESH_TTL_HOURS = 6
YEARS_OF_HISTORY = 10
FRED_CSV = "https://fred.stlouisfed.org/graph/fredgraph.csv"
FRED_API = "https://api.stlouisfed.org/fred/series/observations"
# A real browser User-Agent: FRED's download endpoint tarpits unusual agents.
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/125.0 Safari/537.36",
    "Accept": "text/csv,application/json,*/*",
}
REQUEST_TIMEOUT = 45
MAX_RETRIES = 3

# ------------------------------------------------------------------ indicator config
# transform: "level" | "yoy" (year-over-year % change) | "scale" (divide by `factor`)
INDICATORS = [
    {
        "id": "NGDPRSAXDCINQ", "name": "Real GDP growth",
        "units": "% change, year over year", "freq": "Quarterly",
        "transform": "yoy", "periods": 4,
        "source": "IMF (via FRED): Real Gross Domestic Product for India, SA",
        "url": "https://fred.stlouisfed.org/series/NGDPRSAXDCINQ",
        "note": "YoY % change of real GDP (seasonally adjusted, national currency).",
    },
    {
        "id": "INDCPIALLMINMEI", "name": "CPI inflation",
        "units": "% change, year over year", "freq": "Monthly",
        "transform": "yoy", "periods": 12,
        "source": "OECD / India NSO (via FRED): Consumer Price Index, Total for India",
        "url": "https://fred.stlouisfed.org/series/INDCPIALLMINMEI",
        "note": "YoY % change of the CPI index (2015 = 100).",
    },
    {
        "id": "INDIRLTLT01STM", "name": "10-year government bond yield",
        "units": "Percent per annum", "freq": "Monthly",
        "transform": "level", "periods": None,
        "source": "OECD (via FRED): 10-Year Government Bond Yields, Main, for India",
        "url": "https://fred.stlouisfed.org/series/INDIRLTLT01STM",
        "note": "Monthly average yield on the benchmark 10-year government bond.",
    },
    {
        "id": "INDPROINDMISMEI", "name": "Industrial production growth",
        "units": "% change, year over year", "freq": "Monthly",
        "transform": "yoy", "periods": 12,
        "source": "OECD / India MoSPI (via FRED): Production of Total Industry for India",
        "url": "https://fred.stlouisfed.org/series/INDPROINDMISMEI",
        "note": "YoY % change of the total industrial production index (2015 = 100).",
    },
    {
        "id": "DEXINUS", "name": "USD/INR exchange rate",
        "units": "Indian rupees per 1 US dollar", "freq": "Daily (business days)",
        "transform": "level", "periods": None,
        "source": "Federal Reserve Board, H.10 (via FRED): INR to USD Spot Exchange Rate",
        "url": "https://fred.stlouisfed.org/series/DEXINUS",
        "note": "Quoted as INR per 1 USD: a RISE means the rupee has DEPRECIATED.",
    },
    {
        "id": "TRESEGINM052N", "name": "FX reserves (excl. gold)",
        "units": "US$ billions", "freq": "Monthly",
        "transform": "scale", "factor": 1e9, "periods": None,
        "source": "IMF IFS / RBI (via FRED): Total Reserves excluding Gold for India",
        "url": "https://fred.stlouisfed.org/series/TRESEGINM052N",
        "note": "End-of-period US$ reserves excluding gold, shown in US$ billions "
                "(raw FRED units are US dollars).",
    },
]


# ------------------------------------------------------------------ data layer
def _parse_fred_csv(text, series_id):
    df = pd.read_csv(io.StringIO(text))
    df.columns = [str(c).strip() for c in df.columns]
    date_col = df.columns[0]           # "observation_date" or "DATE"
    val_col = series_id if series_id in df.columns else df.columns[1]
    out = pd.DataFrame({
        "date": pd.to_datetime(df[date_col], errors="coerce"),
        "value": pd.to_numeric(df[val_col].replace(".", pd.NA), errors="coerce"),
    }).dropna()
    return out.reset_index(drop=True)


def _parse_fred_json(payload):
    obs = payload.get("observations", [])
    out = pd.DataFrame({
        "date": pd.to_datetime([o.get("date") for o in obs], errors="coerce"),
        "value": pd.to_numeric([o.get("value") for o in obs], errors="coerce"),  # "." -> NaN
    }).dropna()
    return out.reset_index(drop=True)


def _start_date():
    """Only pull enough history for the charts, so each request is small and fast."""
    return (dt.date.today() - dt.timedelta(days=365 * (YEARS_OF_HISTORY + 2))).isoformat()


def _fetch_one(sid, api_key):
    """Fetch one series with retries. Uses the official FRED API when a key is
    configured (reliable from a data center); otherwise tries the public CSV endpoint
    once with a short timeout (it is often blocked for data-center IPs, so fail fast and
    surface the add-a-key guidance rather than hanging)."""
    retries = MAX_RETRIES if api_key else 1
    timeout = REQUEST_TIMEOUT if api_key else 12
    last = None
    for attempt in range(retries):
        try:
            if api_key:
                params = {"series_id": sid, "api_key": api_key, "file_type": "json",
                          "observation_start": _start_date()}
                r = requests.get(FRED_API, params=params, headers=HEADERS, timeout=timeout)
                r.raise_for_status()
                df = _parse_fred_json(r.json())
            else:
                params = {"id": sid, "cosd": _start_date()}
                r = requests.get(FRED_CSV, params=params, headers=HEADERS, timeout=timeout)
                r.raise_for_status()
                df = _parse_fred_csv(r.text, sid)
            if df.empty:
                raise ValueError("no observations parsed")
            return df, None
        except Exception as e:  # noqa: BLE001
            last = f"{type(e).__name__}: {e}"
            if attempt < retries - 1:
                time.sleep(1.5 * (attempt + 1))
    return None, last


@st.cache_data(ttl=REFRESH_TTL_HOURS * 3600, show_spinner="Fetching latest data from FRED...")
def fetch_all(series_ids):
    """Fetch every series (in parallel) and stamp the moment of this retrieval."""
    try:
        api_key = st.secrets.get("FRED_API_KEY")
    except Exception:  # noqa: BLE001
        api_key = None

    data, errors = {}, {}
    with concurrent.futures.ThreadPoolExecutor(max_workers=3) as ex:
        futures = {ex.submit(_fetch_one, sid, api_key): sid for sid in series_ids}
        for fut in concurrent.futures.as_completed(futures):
            sid = futures[fut]
            df, err = fut.result()
            if df is not None:
                data[sid] = df
            else:
                errors[sid] = err
    fetched_at = dt.datetime.now(dt.timezone.utc)
    return data, errors, fetched_at


def transform(df, cfg):
    s = df.copy().sort_values("date")
    if cfg["transform"] == "yoy":
        s["value"] = s["value"].pct_change(cfg["periods"]) * 100.0
        s = s.dropna()
    elif cfg["transform"] == "scale":
        s["value"] = s["value"] / cfg["factor"]
    return s


def recent(df, years=YEARS_OF_HISTORY):
    if df.empty:
        return df
    cutoff = df["date"].max() - pd.DateOffset(years=years)
    return df[df["date"] >= cutoff]


def make_chart(df, cfg):
    y_title = cfg["units"]
    base = alt.Chart(df).encode(
        x=alt.X("date:T", title=None),
        y=alt.Y("value:Q", title=y_title, scale=alt.Scale(zero=False)),
        tooltip=[alt.Tooltip("date:T", title="Date"),
                 alt.Tooltip("value:Q", title=cfg["name"], format=",.2f")],
    )
    line = base.mark_line(color="#1f4e79", strokeWidth=2)
    layers = [line]
    if cfg["transform"] == "yoy":
        layers.insert(0, alt.Chart(pd.DataFrame({"y": [0]})).mark_rule(
            color="#999", strokeDash=[4, 4]).encode(y="y:Q"))
    return alt.layer(*layers).properties(height=240)


# ------------------------------------------------------------------ UI
st.title("India Economy Monitor")
st.caption("Is India's growth holding up while inflation and the rupee stay under control? "
           "Six indicators from primary sources, refreshed automatically.")

ids = [c["id"] for c in INDICATORS]

col_a, col_b = st.columns([1, 3])
with col_a:
    if st.button("Refresh now", width="stretch"):
        fetch_all.clear()
        st.rerun()

data, errors, fetched_at = fetch_all(tuple(ids))
local = fetched_at.astimezone()  # viewer-local time
with col_b:
    st.markdown(
        f"**Last successful data refresh:** {local:%Y-%m-%d %H:%M %Z} "
        f"&nbsp;·&nbsp; auto-refreshes every {REFRESH_TTL_HOURS} h "
        f"&nbsp;·&nbsp; source: FRED (primary sources cited per chart)")

if errors:
    st.warning("Some series could not be retrieved this cycle: "
               + ", ".join(f"{k} ({v})" for k, v in errors.items())
               + ".  If this persists, add a free FRED API key as a Streamlit secret "
                 "named FRED_API_KEY (get one at fred.stlouisfed.org/docs/api/api_key.html) "
                 "and the app will use the official FRED API instead of the public CSV endpoint.")

# summary table of latest observations ------------------------------------------------
summary_rows = []
charts = {}
for cfg in INDICATORS:
    if cfg["id"] not in data:
        continue
    t = transform(data[cfg["id"]], cfg)
    charts[cfg["id"]] = t
    if not t.empty:
        last = t.iloc[-1]
        summary_rows.append({
            "Indicator": cfg["name"],
            "Latest value": f"{last['value']:,.2f}",
            "Units": cfg["units"],
            "Latest obs. date": pd.to_datetime(last["date"]).strftime("%Y-%m-%d"),
            "Frequency": cfg["freq"],
        })

st.subheader("Latest observations")
st.dataframe(pd.DataFrame(summary_rows), width="stretch", hide_index=True)

# charts grid -------------------------------------------------------------------------
st.subheader("Charts")
cols = st.columns(2)
for i, cfg in enumerate(INDICATORS):
    c = cols[i % 2]
    with c:
        st.markdown(f"**{cfg['name']}**  \n*{cfg['units']} · {cfg['freq']}*")
        if cfg["id"] not in charts or charts[cfg["id"]].empty:
            st.info("Data unavailable this refresh cycle.")
            continue
        t = recent(charts[cfg["id"]])
        st.altair_chart(make_chart(t, cfg), use_container_width=True)
        last = charts[cfg["id"]].iloc[-1]
        st.caption(
            f"Latest: {last['value']:,.2f} ({cfg['units']}) on "
            f"{pd.to_datetime(last['date']).strftime('%Y-%m-%d')}. "
            f"{cfg['note']} Source: [{cfg['source']}]({cfg['url']})."
        )

# sources & method --------------------------------------------------------------------
with st.expander("Sources, units, and method", expanded=False):
    st.markdown(
        "All series are retrieved from **FRED** (Federal Reserve Bank of St. Louis), "
        "which republishes each series from its primary source with attribution. "
        "Primary sources are the Reserve Bank of India, India's Ministry of Statistics "
        "(MoSPI / NSO), the IMF, the OECD, and the Federal Reserve Board.\n\n"
        "**Transformations.** Year-over-year growth is computed as the percent change "
        "versus 12 months earlier (monthly series) or 4 quarters earlier (GDP). FX "
        "reserves are shown in US$ billions (raw units are US dollars). Other series are "
        "shown as published.\n\n"
        "**Exchange-rate convention.** USD/INR is quoted as Indian rupees per 1 US "
        "dollar; a higher number means the rupee has weakened.\n\n"
        f"**Sample period.** Charts show roughly the last {YEARS_OF_HISTORY} years for "
        "context.\n\n"
        "**Refresh.** The *last successful data refresh* timestamp above is the moment "
        "the app last pulled from FRED; it is distinct from each series' *latest "
        f"observation date*. Data are cached for {REFRESH_TTL_HOURS} hours and re-fetched "
        "on the next visit afterward."
    )
    for cfg in INDICATORS:
        st.markdown(f"- **{cfg['name']}** (`{cfg['id']}`) — {cfg['units']}, "
                    f"{cfg['freq']}. [{cfg['source']}]({cfg['url']})")

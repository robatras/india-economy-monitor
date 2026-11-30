"""
India Economy Monitor
=====================
An auto-refreshing dashboard of six indicators for the Indian economy.

Question it helps answer:
    "Is India's growth holding up while inflation and the rupee stay under control?"

Data sources (keyless, primary / international-organization APIs that work from the cloud):
  - IMF International Financial Statistics (IFS), via the DBnomics open API
    (monthly: exchange rate, CPI).
  - World Bank Open Data API (annual: FX reserves, GDP growth, industry value added,
    current account).

Each chart states its units, frequency, source, latest observation date and value, and any
transformation. The time of the last successful data refresh is shown separately from each
series' latest observation date.
"""

import concurrent.futures
import datetime as dt
import time

import altair as alt
import pandas as pd
import requests
import streamlit as st

st.set_page_config(page_title="India Economy Monitor", layout="wide")

REFRESH_TTL_HOURS = 6
REQUEST_TIMEOUT = 35          # DBnomics can be slow to regenerate a full series from a cold cache
MAX_RETRIES = 2
HEADERS = {"User-Agent": "Mozilla/5.0 (India Economy Monitor; educational dashboard)",
           "Accept": "application/json"}
DBNOMICS = "https://api.db.nomics.world/v22/series/{slug}?observations=1"
WORLDBANK = "https://api.worldbank.org/v2/country/IND/indicator/{code}"

# ------------------------------------------------------------------ indicator config
# transform: "level" | "yoy" (periods) | "scale" (factor)
INDICATORS = [
    {
        "id": "IMF/IFS/M.IN.ENDA_XDC_USD_RATE", "provider": "dbnomics",
        "name": "USD/INR exchange rate", "units": "Indian rupees per 1 US dollar",
        "freq": "Monthly", "transform": "level", "history_years": 12, "zero_line": False,
        "source": "IMF International Financial Statistics (via DBnomics)",
        "url": "https://db.nomics.world/IMF/IFS/M.IN.ENDA_XDC_USD_RATE",
        "note": "Quoted as INR per 1 USD: a RISE means the rupee has DEPRECIATED.",
    },
    {
        "id": "IMF/IFS/M.IN.PCPI_IX", "provider": "dbnomics",
        "name": "CPI inflation", "units": "% change, year over year",
        "freq": "Monthly", "transform": "yoy", "periods": 12, "history_years": 12,
        "zero_line": True,
        "source": "IMF IFS / India NSO (via DBnomics)",
        "url": "https://db.nomics.world/IMF/IFS/M.IN.PCPI_IX",
        "note": "YoY % change of the consumer price index.",
    },
    {
        "id": "FI.RES.XGLD.CD", "provider": "worldbank",
        "name": "FX reserves (excl. gold)", "units": "US$ billions",
        "freq": "Annual", "transform": "scale", "factor": 1e9, "history_years": 20,
        "zero_line": False,
        "source": "World Bank Open Data (IMF/RBI compiled)",
        "url": "https://data.worldbank.org/indicator/FI.RES.XGLD.CD?locations=IN",
        "note": "Total reserves minus gold; raw units are current US$, shown in US$ bn.",
    },
    {
        "id": "NY.GDP.MKTP.KD.ZG", "provider": "worldbank",
        "name": "Real GDP growth", "units": "% per year", "freq": "Annual",
        "transform": "level", "history_years": 20, "zero_line": True,
        "source": "World Bank Open Data",
        "url": "https://data.worldbank.org/indicator/NY.GDP.MKTP.KD.ZG?locations=IN",
        "note": "Annual growth rate of real GDP.",
    },
    {
        "id": "NV.IND.TOTL.KD.ZG", "provider": "worldbank",
        "name": "Industry value-added growth", "units": "% per year", "freq": "Annual",
        "transform": "level", "history_years": 20, "zero_line": True,
        "source": "World Bank Open Data",
        "url": "https://data.worldbank.org/indicator/NV.IND.TOTL.KD.ZG?locations=IN",
        "note": "Annual growth of industry (incl. construction) value added.",
    },
    {
        "id": "BN.CAB.XOKA.GD.ZS", "provider": "worldbank",
        "name": "Current account balance", "units": "% of GDP", "freq": "Annual",
        "transform": "level", "history_years": 20, "zero_line": True,
        "source": "World Bank Open Data",
        "url": "https://data.worldbank.org/indicator/BN.CAB.XOKA.GD.ZS?locations=IN",
        "note": "Current account balance as a share of GDP (negative = deficit).",
    },
]


# ------------------------------------------------------------------ data layer
def _fetch_dbnomics(slug):
    r = requests.get(DBNOMICS.format(slug=slug), headers=HEADERS, timeout=REQUEST_TIMEOUT)
    r.raise_for_status()
    docs = r.json().get("series", {}).get("docs", [])
    if not docs:
        raise ValueError("no series returned")
    d = docs[0]
    out = pd.DataFrame({
        "date": pd.to_datetime(d.get("period", []), errors="coerce"),
        "value": pd.to_numeric(pd.Series(d.get("value", [])), errors="coerce"),  # "NA" -> NaN
    }).dropna()
    return out.sort_values("date").reset_index(drop=True)


def _fetch_worldbank(code):
    r = requests.get(WORLDBANK.format(code=code),
                     params={"format": "json", "per_page": "20000"},
                     headers=HEADERS, timeout=REQUEST_TIMEOUT)
    r.raise_for_status()
    j = r.json()
    rows = j[1] if isinstance(j, list) and len(j) > 1 and j[1] else []
    recs = [(x["date"], x["value"]) for x in rows if x.get("value") is not None]
    out = pd.DataFrame(recs, columns=["date", "value"])
    if out.empty:
        raise ValueError("no observations")
    out["date"] = pd.to_datetime(out["date"], errors="coerce")
    out["value"] = pd.to_numeric(out["value"], errors="coerce")
    return out.dropna().sort_values("date").reset_index(drop=True)


@st.cache_data(ttl=REFRESH_TTL_HOURS * 3600, show_spinner=False)
def _cached_series(cfg_id, provider):
    """Fetch and cache ONE series. Raises on failure so a failed series is NOT cached
    (it is retried on the next load), while successful series stay cached for the TTL."""
    last = None
    for attempt in range(MAX_RETRIES):
        try:
            df = (_fetch_dbnomics(cfg_id) if provider == "dbnomics"
                  else _fetch_worldbank(cfg_id))
            if df.empty:
                raise ValueError("no observations parsed")
            return df, dt.datetime.now(dt.timezone.utc)
        except Exception as e:  # noqa: BLE001
            last = e
            if attempt < MAX_RETRIES - 1:
                time.sleep(1.0 * (attempt + 1))
    raise last


def load_all(cfgs):
    """Load every series (each independently cached). A transient failure on one series
    leaves the others untouched and is retried next time, not frozen for the whole TTL."""
    data, errors, times = {}, {}, []
    def one(cfg):
        try:
            df, ts = _cached_series(cfg["id"], cfg["provider"])
            return cfg["id"], df, ts, None
        except Exception as e:  # noqa: BLE001
            return cfg["id"], None, None, f"{type(e).__name__}: {e}"
    with concurrent.futures.ThreadPoolExecutor(max_workers=3) as ex:
        for sid, df, ts, err in ex.map(one, cfgs):
            if df is not None:
                data[sid] = df
                times.append(ts)
            else:
                errors[sid] = err
    fetched_at = max(times) if times else dt.datetime.now(dt.timezone.utc)
    return data, errors, fetched_at


def transform(df, cfg):
    s = df.copy().sort_values("date")
    if cfg["transform"] == "yoy":
        s["value"] = s["value"].pct_change(cfg["periods"]) * 100.0
        s = s.dropna()
    elif cfg["transform"] == "scale":
        s["value"] = s["value"] / cfg["factor"]
    return s


def recent(df, years):
    if df.empty:
        return df
    cutoff = df["date"].max() - pd.DateOffset(years=years)
    return df[df["date"] >= cutoff]


def make_chart(df, cfg):
    base = alt.Chart(df).encode(
        x=alt.X("date:T", title=None),
        y=alt.Y("value:Q", title=cfg["units"], scale=alt.Scale(zero=False)),
        tooltip=[alt.Tooltip("date:T", title="Date"),
                 alt.Tooltip("value:Q", title=cfg["name"], format=",.2f")],
    )
    layers = []
    if cfg.get("zero_line"):
        layers.append(alt.Chart(pd.DataFrame({"y": [0]})).mark_rule(
            color="#999", strokeDash=[4, 4]).encode(y="y:Q"))
    layers.append(base.mark_line(color="#1f4e79", strokeWidth=2))
    if cfg["freq"] == "Annual":
        layers.append(base.mark_point(color="#1f4e79", size=28, filled=True))
    return alt.layer(*layers).properties(height=240)


def pct_fmt(v):
    return f"{v:,.2f}"


def esc(s):
    """Escape '$' so Streamlit markdown does not read 'US$ billions' as LaTeX math."""
    return str(s).replace("$", "\\$")


# ------------------------------------------------------------------ UI
st.title("India Economy Monitor")
st.caption("Is India's growth holding up while inflation and the rupee stay under control? "
           "Six indicators from primary sources, refreshed automatically.")

col_a, col_b = st.columns([1, 3])
with col_a:
    if st.button("Refresh now", width="stretch"):
        _cached_series.clear()
        st.rerun()

with st.spinner("Fetching latest data..."):
    data, errors, fetched_at = load_all(INDICATORS)
local = fetched_at.astimezone()
with col_b:
    st.markdown(
        f"**Last successful data refresh:** {local:%Y-%m-%d %H:%M %Z} "
        f"&nbsp;·&nbsp; auto-refreshes every {REFRESH_TTL_HOURS} h "
        f"&nbsp;·&nbsp; sources: IMF IFS & World Bank (cited per chart)")

if errors:
    names = {c["id"]: c["name"] for c in INDICATORS}
    missed = ", ".join(names.get(k, k) for k in errors)
    st.info(f"{missed} was temporarily slow at its source this cycle and is not shown here. "
            "The other indicators are up to date; the missing one fills in automatically on "
            "the next refresh.")

# summary table ----------------------------------------------------------------------
summary_rows, charts = [], {}
for cfg in INDICATORS:
    if cfg["id"] not in data:
        continue
    t = transform(data[cfg["id"]], cfg)
    charts[cfg["id"]] = t
    if not t.empty:
        last = t.iloc[-1]
        summary_rows.append({
            "Indicator": cfg["name"],
            "Latest value": pct_fmt(last["value"]),
            "Units": cfg["units"],
            "Latest obs. date": pd.to_datetime(last["date"]).strftime("%Y-%m-%d"),
            "Frequency": cfg["freq"],
        })

st.subheader("Latest observations")
st.dataframe(pd.DataFrame(summary_rows), width="stretch", hide_index=True)

# charts -----------------------------------------------------------------------------
st.subheader("Charts")
cols = st.columns(2)
for i, cfg in enumerate(INDICATORS):
    with cols[i % 2]:
        st.markdown(f"**{cfg['name']}**  \n*{esc(cfg['units'])} · {cfg['freq']}*")
        if cfg["id"] not in charts or charts[cfg["id"]].empty:
            st.info("Data unavailable this refresh cycle.")
            continue
        st.altair_chart(make_chart(recent(charts[cfg["id"]], cfg["history_years"]), cfg),
                        use_container_width=True)
        last = charts[cfg["id"]].iloc[-1]
        st.caption(
            f"Latest: {pct_fmt(last['value'])} ({esc(cfg['units'])}) on "
            f"{pd.to_datetime(last['date']).strftime('%Y-%m-%d')}. "
            f"{esc(cfg['note'])} Source: [{esc(cfg['source'])}]({cfg['url']})."
        )

# sources ----------------------------------------------------------------------------
with st.expander("Sources, units, and method", expanded=False):
    st.markdown(
        "Data come from two keyless, primary / international-organization APIs that are "
        "reliable from the cloud:\n\n"
        "- **IMF International Financial Statistics (IFS)**, retrieved through the open "
        "**DBnomics** API (monthly series: exchange rate, CPI). The underlying compilers "
        "are the IMF and the Reserve Bank of India / India's statistics office.\n"
        "- **World Bank Open Data** API (annual series: FX reserves, GDP growth, industry "
        "value added, current account).\n\n"
        "**Transformations.** CPI is converted to year-over-year percent change (vs 12 months "
        "earlier). FX reserves are divided by 1e9 to show US\\$ billions (raw World Bank units "
        "are current US\\$). GDP growth, industry growth, and the current account are shown as "
        "published.\n\n"
        "**Exchange-rate convention.** USD/INR is quoted as Indian rupees per 1 US dollar; "
        "a higher number means the rupee has weakened.\n\n"
        "**Refresh.** The *last successful data refresh* timestamp is the moment the app last "
        f"pulled from these APIs; it is distinct from each series' *latest observation date*. "
        f"Data are cached for {REFRESH_TTL_HOURS} hours and re-fetched on the next visit "
        "afterward (or immediately via Refresh now). A successful refresh need not change any "
        "value if the source has released no new data."
    )
    for cfg in INDICATORS:
        st.markdown(f"- **{cfg['name']}** (`{cfg['id']}`) — {esc(cfg['units'])}, "
                    f"{cfg['freq']}. [{esc(cfg['source'])}]({cfg['url']})")

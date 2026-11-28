# India Economy Monitor

An auto-refreshing Streamlit dashboard that tracks six indicators of the Indian economy
to answer one question: **is India's growth holding up while inflation and the rupee stay
under control?**

## Indicators

| Indicator | FRED ID | Units | Frequency | Transform | Primary source (via FRED) |
|---|---|---|---|---|---|
| Real GDP growth | `NGDPRSAXDCINQ` | % YoY | Quarterly | YoY % (vs 4 quarters) | IMF |
| CPI inflation | `INDCPIALLMINMEI` | % YoY | Monthly | YoY % (vs 12 months) | OECD / India NSO |
| 10-year govt bond yield | `INDIRLTLT01STM` | % p.a. | Monthly | level | OECD |
| Industrial production growth | `INDPROINDMISMEI` | % YoY | Monthly | YoY % (vs 12 months) | OECD / India MoSPI |
| USD/INR exchange rate | `DEXINUS` | INR per 1 USD | Daily | level | Federal Reserve Board H.10 |
| FX reserves (excl. gold) | `TRESEGINM052N` | US$ billions | Monthly | ÷ 1e9 | IMF IFS / RBI |

Data are retrieved from **FRED** (Federal Reserve Bank of St. Louis), which republishes
each series from its primary source with attribution. Each chart on the dashboard shows
its units, frequency, source link, latest observation date and value, and any transform.

**Exchange-rate convention:** USD/INR is quoted as rupees per 1 US dollar; a higher number
means the rupee has weakened.

## Refresh

- Data are cached for **6 hours** (`REFRESH_TTL_HOURS`) and re-fetched automatically on the
  next visit after that window; there is also a **Refresh now** button.
- The **last successful data refresh** timestamp (when the app last pulled from FRED) is
  shown at the top, separately from each series' **latest observation date**.

## Run locally

```bash
pip install -r requirements.txt
streamlit run app.py
```

## Deploy on Streamlit Community Cloud

1. Push `app.py`, `requirements.txt`, `README.md` to a public GitHub repo.
2. share.streamlit.io → New app → pick the repo, main file `app.py` → Deploy.
   Streamlit Cloud has open internet, so the FRED fetch works there.

## Verify

- **Refresh evidence:** click **Refresh now** and note the updated timestamp (a successful
  refresh need not change values if FRED has released nothing new).
- **Observation check:** pick one series, read its latest value/date on the dashboard, and
  compare to the same series' table on FRED (the chart's source link) or the original
  publisher (e.g., RBI reference rate for USD/INR, MoSPI for CPI).

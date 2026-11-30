# India Economy Monitor

An auto-refreshing Streamlit dashboard that tracks six indicators of the Indian economy
to answer one question: **is India's growth holding up while inflation and the rupee stay
under control?**

## Indicators

| Indicator | Units | Frequency | Transform | Source (keyless API) |
|---|---|---|---|---|
| USD/INR exchange rate | INR per 1 USD | Monthly | (INR/EUR) ÷ (USD/EUR) | European Central Bank |
| CPI inflation | % per year | Annual | level | World Bank Open Data |
| FX reserves (excl. gold) | US$ billions | Annual | ÷ 1e9 (US$ → bn) | World Bank Open Data |
| Real GDP growth | % per year | Annual | level | World Bank Open Data |
| Industry value-added growth | % per year | Annual | level | World Bank Open Data |
| Current account balance | % of GDP | Annual | level | World Bank Open Data |

Data come from two **keyless, primary / international-organization APIs** that are reliable
from cloud hosts:

- **European Central Bank (ECB)** euro reference rates (`https://data-api.ecb.europa.eu`)
  for the monthly USD/INR, derived as (INR per EUR) / (USD per EUR).
- **World Bank Open Data** API (`https://api.worldbank.org`) for the annual series
  (CPI inflation, FX reserves, GDP growth, industry value added, current account).

(FRED's public download endpoint blocks data-center IPs and the DBnomics mirror of IMF IFS
was intermittently slow from the cloud, so these two fast, keyless primary sources are used
instead; the underlying compilers include the ECB, the IMF, the Reserve Bank of India /
India's statistics office, and the World Bank.)

**Exchange-rate convention:** USD/INR is quoted as rupees per 1 US dollar; a higher number
means the rupee has weakened.

## Refresh

- Data are cached for **6 hours** and re-fetched automatically on the next visit after that
  window; there is also a **Refresh now** button.
- The **last successful data refresh** timestamp (when the app last pulled from the APIs) is
  shown at the top, separately from each series' **latest observation date**.

## Run locally

```bash
pip install -r requirements.txt
streamlit run app.py
```

## Deploy on Streamlit Community Cloud

1. Push `app.py`, `requirements.txt`, `README.md` to a public GitHub repo.
2. share.streamlit.io → New app → pick the repo, main file `app.py` → Deploy.
   No secrets or API keys are required.

## Verify

- **Refresh evidence:** click **Refresh now** and note the updated timestamp (a successful
  refresh need not change values if the source has released nothing new).
- **Observation check:** pick one series, read its latest value/date on the dashboard, and
  compare to the same series on DBnomics or the World Bank (each chart's source link).

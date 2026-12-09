"""The development sample (spec 14): 48 firms in six supply chains, with Events of 2021-2023.

Sectioning, the passage filter and the extraction and typing prompts are developed on these firms'
filings, so Gold set test items come from other firms (ADR-0012). The years lie before the Training
cutoff, so the Final holdout stays untouched; they are dense in supply-chain disclosures (the chip
shortage, then destocking); and cover-page tickers were mandatory by then. The sample covers the
filer types and corner cases the pipeline must handle: 20-F and 6-K filers (TSMC, ASML), a 40-F
filer (Magna), an acquisition (Xilinx, 2022), a bankruptcy (Bed Bath & Beyond, 2023), a rename
(AmerisourceBergen to Cencora, 2023) and a spin-off (GE HealthCare, 2023).
"""

FIRST_EVENT_YEAR = 2021
LAST_EVENT_YEAR = 2023
# Links for the first Events come from the annual reports of the year before, and their Novelty
# from the disclosures of the year before.
FIRST_ANNUAL_REPORT_YEAR = 2020
FIRST_DISCLOSURE_YEAR = 2020

# CIK: (ticker in the sample years, supply chain).
FIRMS: dict[int, tuple[str, str]] = {
    320193: ("AAPL", "Apple and handset chips"),
    804328: ("QCOM", "Apple and handset chips"),
    1730168: ("AVGO", "Apple and handset chips"),
    4127: ("SWKS", "Apple and handset chips"),
    1604778: ("QRVO", "Apple and handset chips"),
    772406: ("CRUS", "Apple and handset chips"),
    24741: ("GLW", "Apple and handset chips"),
    898293: ("JBL", "Apple and handset chips"),
    1633978: ("LITE", "Apple and handset chips"),
    1046179: ("TSM", "Apple and handset chips"),
    1045810: ("NVDA", "Semiconductors and equipment"),
    2488: ("AMD", "Semiconductors and equipment"),
    743988: ("XLNX", "Semiconductors and equipment"),
    723125: ("MU", "Semiconductors and equipment"),
    50863: ("INTC", "Semiconductors and equipment"),
    6951: ("AMAT", "Semiconductors and equipment"),
    707549: ("LRCX", "Semiconductors and equipment"),
    319201: ("KLAC", "Semiconductors and equipment"),
    937966: ("ASML", "Semiconductors and equipment"),
    1375365: ("SMCI", "Semiconductors and equipment"),
    1571996: ("DELL", "Semiconductors and equipment"),
    37996: ("F", "Autos"),
    1467858: ("GM", "Autos"),
    1318605: ("TSLA", "Autos"),
    1521332: ("APTV", "Autos"),
    908255: ("BWA", "Autos"),
    842162: ("LEA", "Autos"),
    1111335: ("VC", "Autos"),
    749098: ("MGA", "Autos"),
    42582: ("GT", "Autos"),
    12927: ("BA", "Aerospace"),
    1364885: ("SPR", "Aerospace"),
    717605: ("HXL", "Aerospace"),
    4281: ("HWM", "Aerospace"),
    40545: ("GE", "Aerospace"),
    1260221: ("TDG", "Aerospace"),
    104169: ("WMT", "Retail and consumer goods"),
    27419: ("TGT", "Retail and consumer goods"),
    80424: ("PG", "Retail and consumer goods"),
    21076: ("CLX", "Retail and consumer goods"),
    46080: ("HAS", "Retail and consumer goods"),
    63276: ("MAT", "Retail and consumer goods"),
    886158: ("BBBY", "Retail and consumer goods"),
    927653: ("MCK", "Drug distribution"),
    721371: ("CAH", "Drug distribution"),
    1140859: ("COR", "Drug distribution"),
    64803: ("CVS", "Drug distribution"),
    1618921: ("WBA", "Drug distribution"),
}

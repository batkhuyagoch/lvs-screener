"""S&P 500 stock universe with sector mapping."""

SP500 = [
    # Communication Services
    "META","GOOGL","NFLX","T","TMUS","VZ","CMCSA","DIS","CHTR","EA","TTWO","OMC","IPG","LYV",
    # Consumer Discretionary
    "AMZN","TSLA","HD","MCD","NKE","LOW","SBUX","TJX","BKNG","ABNB","CMG","ORLY","AZO","ROST",
    "MAR","HLT","DHI","LEN","GM","F","EBAY","YUM","DRI","GRMN","GPC","POOL","PHM","NVR","DECK",
    "ULTA","BBY","APTV","EXPE","LVS","WYNN","CZR","MGM","RCL","CCL","TPR","RL","HAS","BWA","KMX",
    # Consumer Staples
    "PG","KO","PEP","COST","WMT","PM","MO","MDLZ","CL","EL","KMB","GIS","ADM","SYY","HSY",
    "KHC","STZ","MKC","CHD","CAG","CLX","SJM","HRL","CPB","TAP","KDP","MNST","TSN","WBA","LW",
    # Energy
    "XOM","CVX","COP","EOG","SLB","MPC","PSX","VLO","OXY","HAL","FANG","DVN","BKR","CTRA",
    "MRO","APA","TRGP","WMB","OKE","KMI","EQT",
    # Financials
    "BRK-B","JPM","V","MA","BAC","WFC","GS","MS","SCHW","AXP","BLK","C","SPGI","CB","MMC",
    "ICE","CME","AON","PGR","MCO","AJG","MET","AFL","PRU","TRV","AIG","ALL","BK","STT","FITB",
    "USB","PNC","TFC","COF","DFS","HBAN","CFG","MTB","KEY","NTRS","RF","CINF","RJF","MSCI",
    "FDS","NDAQ","CBOE","ACGL","WRB","BRO","FI","SYF",
    # Health Care
    "UNH","JNJ","LLY","ABBV","MRK","TMO","ABT","PFE","DHR","BMY","AMGN","MDT","ISRG","GILD",
    "VRTX","CI","ELV","SYK","BSX","REGN","ZTS","BDX","HCA","EW","IDXX","IQV","MCK","CAH",
    "COR","A","DXCM","ALGN","HOLX","BAX","RMD","PODD","VTRS","INCY","MOH","HUM","CNC","BIIB",
    "WAT","COO","WST",
    # Industrials
    "GE","CAT","UNP","HON","RTX","BA","DE","UPS","LMT","ADP","ETN","NOC","GD","WM","CSX",
    "NSC","ITW","EMR","TT","PH","CTAS","CARR","OTIS","JCI","PCAR","CPRT","RSG","FAST","VRSK",
    "AME","FDX","ROK","GWW","DOV","ODFL","IR","XYL","WAB","DAL","LUV","UAL","HWM","TDG",
    "HII","LHX","AXON","TXT","SWK","PAYX","NDSN","PWR","HUBB","IEX","JBHT","CHRW","EFX",
    "LDOS","J","SNA","MAS","BR","BLDR","ACM",
    # Information Technology
    "AAPL","MSFT","NVDA","AVGO","CRM","ADBE","AMD","CSCO","ACN","ORCL","IBM","INTC","INTU",
    "TXN","QCOM","AMAT","NOW","ADI","LRCX","MU","KLAC","SNPS","CDNS","MCHP","FTNT","PANW",
    "MSI","APH","TEL","NXPI","ON","MPWR","KEYS","IT","HPQ","HPE","GLW","CDW","SWKS","ZBRA",
    "TYL","TRMB","TER","VRSN","CTSH","WDC","STX","FSLR","PTC","EPAM","FFIV","NTAP","FICO",
    "ROP","PLTR","CRWD","DELL",
    # Materials
    "LIN","APD","SHW","ECL","FCX","NEM","NUE","DOW","DD","CTVA","VMC","MLM","PPG","ALB",
    "IFF","EMN","PKG","IP","AVY","CF","MOS","BALL","AMCR",
    # Real Estate
    "PLD","AMT","CCI","EQIX","PSA","SPG","O","WELL","DLR","VICI","AVB","EQR","ARE","MAA",
    "ESS","VTR","SBAC","WY","IRM","INVH","KIM","REG","HST","CPT","UDR","BXP","FRT","EXR","CBRE",
    # Utilities
    "NEE","SO","DUK","CEG","SRE","AEP","D","EXC","XEL","ED","PEG","WEC","AWK","DTE","ETR",
    "FE","PPL","CMS","AEE","CNP","ATO","EVRG","NI","LNT","NRG","PNW",
]

SECTOR_ETF = {
    "Technology": "XLK", "Healthcare": "XLV", "Financial Services": "XLF",
    "Consumer Cyclical": "XLY", "Consumer Defensive": "XLP",
    "Energy": "XLE", "Industrials": "XLI", "Basic Materials": "XLB",
    "Utilities": "XLU", "Real Estate": "XLRE",
    "Communication Services": "XLC",
}


TECH = [
    # Information Technology (S&P 500)
    "AAPL","MSFT","NVDA","AVGO","CRM","ADBE","AMD","CSCO","ACN","ORCL","IBM","INTC","INTU",
    "TXN","QCOM","AMAT","NOW","ADI","LRCX","MU","KLAC","SNPS","CDNS","MCHP","FTNT","PANW",
    "MSI","APH","TEL","NXPI","ON","MPWR","KEYS","IT","HPQ","HPE","GLW","CDW","SWKS","ZBRA",
    "TYL","TRMB","TER","VRSN","CTSH","WDC","STX","FSLR","PTC","EPAM","FFIV","NTAP","FICO",
    "ROP","PLTR","CRWD","DELL",
    # Tech-adjacent Communication Services
    "META","GOOGL","NFLX",
]


def get_universe():
    """Returns deduplicated S&P 500 list."""
    return list(dict.fromkeys(SP500))


def get_tech_universe():
    """Returns tech + tech-adjacent communication services stocks."""
    return list(dict.fromkeys(TECH))

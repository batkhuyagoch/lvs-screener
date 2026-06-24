"""Peer group mapping — direct competitors for relative strength comparison.

Each stock maps to 3-5 direct competitors that actually move together.
Falls back to sector ETF if no peer group defined.
"""

# Hand-curated peer groups — stocks that compete directly
# Format: "TICKER": ["PEER1", "PEER2", "PEER3", ...]
PEER_MAP = {
    # SaaS / Application Software
    "INTU": ["ADBE", "CRM", "HUBS", "PAYC"],
    "ADBE": ["INTU", "CRM", "HUBS", "FIGM"],
    "CRM": ["INTU", "ADBE", "NOW", "HUBS"],
    "NOW": ["CRM", "SNOW", "DDOG", "PLTR"],
    "HUBS": ["CRM", "INTU", "ADBE"],

    # Payments / Fintech
    "V": ["MA", "AXP", "PYPL", "SQ"],
    "MA": ["V", "AXP", "PYPL", "SQ"],
    "AXP": ["V", "MA", "COF", "DFS"],
    "PYPL": ["V", "MA", "SQ", "AFRM"],
    "FI": ["FISV", "GPN", "WEX"],

    # Semiconductors
    "NVDA": ["AMD", "INTC", "AVGO", "QCOM"],
    "AMD": ["NVDA", "INTC", "QCOM", "MRVL"],
    "INTC": ["AMD", "NVDA", "TXN", "QCOM"],
    "AVGO": ["QCOM", "TXN", "MRVL", "NVDA"],
    "QCOM": ["AVGO", "MRVL", "AMD", "NVDA"],
    "TXN": ["ADI", "MCHP", "ON", "NXPI"],
    "ADI": ["TXN", "MCHP", "ON", "NXPI"],
    "MCHP": ["TXN", "ADI", "ON", "NXPI"],
    "NXPI": ["TXN", "ADI", "MCHP", "ON"],
    "ON": ["TXN", "ADI", "MCHP", "NXPI"],
    "MU": ["WDC", "STX"],
    "AMAT": ["LRCX", "KLAC", "TER", "ASML"],
    "LRCX": ["AMAT", "KLAC", "TER"],
    "KLAC": ["AMAT", "LRCX", "TER"],

    # Enterprise Software / IT
    "MSFT": ["AAPL", "GOOGL", "AMZN"],
    "ORCL": ["IBM", "SAP", "MSFT"],
    "IBM": ["ORCL", "ACN", "CTSH"],

    # Consumer Tech
    "AAPL": ["MSFT", "GOOGL", "SAMSUNG"],
    "META": ["GOOGL", "SNAP", "PINS"],
    "GOOGL": ["META", "MSFT", "AMZN"],
    "NFLX": ["DIS", "WBD", "CMCSA"],
    "AMZN": ["WMT", "TGT", "COST", "EBAY"],

    # Managed Care / Health Insurance
    "UNH": ["ELV", "CI", "HUM", "CNC"],
    "ELV": ["UNH", "CI", "HUM", "CNC"],
    "CI": ["UNH", "ELV", "HUM", "CNC"],
    "HUM": ["UNH", "ELV", "CI", "CNC"],
    "CNC": ["UNH", "ELV", "CI", "MOH"],

    # Pharma / Biotech
    "LLY": ["NVO", "MRK", "ABBV", "PFE"],
    "MRK": ["LLY", "PFE", "ABBV", "BMY"],
    "PFE": ["MRK", "LLY", "ABBV", "BMY"],
    "ABBV": ["MRK", "PFE", "BMY", "LLY"],
    "AMGN": ["GILD", "BIIB", "REGN", "VRTX"],
    "GILD": ["AMGN", "BIIB", "REGN"],
    "VRTX": ["REGN", "BIIB", "AMGN"],
    "REGN": ["VRTX", "AMGN", "GILD"],

    # Medical Devices
    "DXCM": ["ABT", "MDT", "ISRG", "BSX"],
    "ISRG": ["SYK", "MDT", "BSX", "EW"],
    "MDT": ["BSX", "SYK", "ABT", "EW"],
    "BSX": ["MDT", "SYK", "ABT", "EW"],
    "SYK": ["MDT", "BSX", "ISRG", "ZBH"],

    # Hospitals
    "HCA": ["THC", "UHS", "CYH"],

    # Banks
    "JPM": ["BAC", "WFC", "C", "GS"],
    "BAC": ["JPM", "WFC", "C"],
    "WFC": ["JPM", "BAC", "C", "USB"],
    "GS": ["MS", "JPM"],
    "MS": ["GS", "JPM"],

    # Insurance
    "BRK-B": ["CB", "TRV", "ALL", "PGR"],
    "PGR": ["ALL", "TRV", "CB"],

    # Exchanges / Market Infrastructure
    "ICE": ["CME", "NDAQ", "CBOE"],
    "CME": ["ICE", "NDAQ", "CBOE"],
    "NDAQ": ["ICE", "CME", "CBOE"],
    "MCO": ["SPGI", "MSCI", "FDS"],
    "SPGI": ["MCO", "MSCI", "FDS"],

    # Credit Scoring
    "FICO": ["EXPN", "EFX", "TRU"],

    # Retail
    "WMT": ["COST", "TGT", "AMZN"],
    "COST": ["WMT", "TGT", "BJ"],
    "TGT": ["WMT", "COST", "DG"],
    "HD": ["LOW", "TSCO"],
    "LOW": ["HD", "TSCO"],

    # Restaurants / QSR
    "MCD": ["SBUX", "YUM", "CMG", "DRI"],
    "SBUX": ["MCD", "CMG", "DPZ"],
    "CMG": ["MCD", "SBUX", "DPZ"],

    # Luxury / Apparel
    "RL": ["TPR", "CPRI", "PVH", "LEVI"],
    "NKE": ["DECK", "ONON", "LULU", "UAA"],
    "DECK": ["NKE", "ONON", "LULU", "CROX"],

    # Consumer Staples
    "PG": ["CL", "KMB", "CHD", "CLX"],
    "KO": ["PEP", "MNST", "KDP"],
    "PEP": ["KO", "MNST", "KDP"],
    "PM": ["MO", "BTI", "IMBBY"],

    # Energy
    "XOM": ["CVX", "COP", "SLB", "EOG"],
    "CVX": ["XOM", "COP", "SLB"],
    "COP": ["XOM", "CVX", "EOG", "FANG"],
    "SLB": ["HAL", "BKR"],

    # Industrials
    "CAT": ["DE", "CNHI"],
    "DE": ["CAT", "AGCO", "CNHI"],
    "GE": ["HON", "RTX", "MMM"],
    "HON": ["GE", "EMR", "ROK"],
    "BA": ["LMT", "RTX", "NOC", "GD"],
    "LMT": ["RTX", "NOC", "GD", "BA"],
    "RTX": ["LMT", "NOC", "GD", "BA"],
    "UPS": ["FDX", "XPO"],
    "FDX": ["UPS", "XPO"],

    # HVAC / Building
    "CARR": ["TT", "JCI", "LII"],

    # Telecom / Cable
    "CHTR": ["CMCSA", "T", "VZ", "TMUS"],
    "CMCSA": ["CHTR", "DIS", "T"],
    "T": ["VZ", "TMUS"],
    "VZ": ["T", "TMUS"],

    # REITs
    "AMT": ["CCI", "SBAC"],
    "EQIX": ["DLR"],
    "PLD": ["STAG", "REXR"],

    # Broadridge / Financial Services
    "BR": ["FIS", "FISV", "FI"],
}


def get_peers(ticker: str) -> list:
    """Get direct competitors for a ticker. Returns empty list if none defined."""
    return PEER_MAP.get(ticker, [])


def get_peer_or_etf(ticker: str, sector: str) -> tuple:
    """Get comparison group: peers if available, sector ETF if not.

    Returns:
        (comparison_tickers: list, comparison_type: str)
        comparison_type is "peers" or "etf"
    """
    peers = get_peers(ticker)
    if peers:
        return peers, "peers"

    # Fallback to sector ETF
    SECTOR_ETF = {
        "Technology": "XLK", "Healthcare": "XLV", "Financial Services": "XLF",
        "Consumer Cyclical": "XLY", "Consumer Defensive": "XLP",
        "Energy": "XLE", "Industrials": "XLI", "Basic Materials": "XLB",
        "Utilities": "XLU", "Real Estate": "XLRE", "Communication Services": "XLC",
    }
    etf = SECTOR_ETF.get(sector, "SPY")
    return [etf], "etf"


def get_peer_return(ticker: str, sector: str, period_days: int = 60) -> tuple:
    """Get peer-relative return over period.

    Returns:
        (relative_strength: float, comparison_type: str, comparison_label: str)
    """
    import yfinance as yf

    peers, comp_type = get_peer_or_etf(ticker, sector)

    # Stock return
    try:
        hist = yf.Ticker(ticker).history(period="6mo")
        if len(hist) < period_days:
            return None, comp_type, ",".join(peers)
        stock_close = hist["Close"]
        stock_ret = float((stock_close.iloc[-1] - stock_close.iloc[-period_days]) / stock_close.iloc[-period_days] * 100)
    except Exception:
        return None, comp_type, ",".join(peers)

    if comp_type == "etf":
        # Single ETF comparison
        try:
            etf_hist = yf.Ticker(peers[0]).history(period="6mo")
            if len(etf_hist) < period_days:
                return None, comp_type, peers[0]
            etf_close = etf_hist["Close"]
            etf_ret = float((etf_close.iloc[-1] - etf_close.iloc[-period_days]) / etf_close.iloc[-period_days] * 100)
            return round(stock_ret - etf_ret, 2), "etf", peers[0]
        except Exception:
            return None, "etf", peers[0]

    # Peer group: average return of all peers
    peer_returns = []
    for peer in peers:
        try:
            ph = yf.Ticker(peer).history(period="6mo")
            if len(ph) >= period_days:
                pc = ph["Close"]
                pr = float((pc.iloc[-1] - pc.iloc[-period_days]) / pc.iloc[-period_days] * 100)
                peer_returns.append(pr)
        except Exception:
            continue

    if not peer_returns:
        return None, "peers", ",".join(peers)

    avg_peer = sum(peer_returns) / len(peer_returns)
    label = ",".join(peers[:3]) + (f"+{len(peers)-3}" if len(peers) > 3 else "")
    return round(stock_ret - avg_peer, 2), "peers", label

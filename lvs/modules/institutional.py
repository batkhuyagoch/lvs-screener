"""M7: Institutional Confirmation — SEC 13F Super Investor Tracking.

Tracks holdings of top value/quality investors via free SEC EDGAR API.
"""

import urllib.request
import json
import time
import os
import re
from datetime import datetime

SUPER_INVESTORS = {
    "0001067983": "Berkshire Hathaway (Buffett)",
    "0001336528": "Pershing Square (Ackman)",
    "0001029160": "Appaloosa (Tepper)",
    "0001536411": "Duquesne (Druckenmiller)",
    "0001061768": "Baupost (Klarman)",
    "0001350694": "Greenlight (Einhorn)",
    "0001037389": "Renaissance Tech",
    "0001009207": "Viking Global",
    "0001040273": "Third Point (Loeb)",
    "0001167557": "Bridgewater (Dalio)",
    "0001364742": "Lone Pine Capital",
    "0001510387": "Coatue Management",
    "0001027451": "ValueAct Capital",
    "0001484148": "Jana Partners",
}

CACHE_DIR = os.path.join(os.path.dirname(os.path.dirname(__file__)), "..", "output", "13f_cache")
_HEADERS = {"User-Agent": "LVS-Screener research@lvs-screener.com"}

TICKER_13F_MAP = {
    "AAPL": "APPLE", "MSFT": "MICROSOFT", "GOOGL": "ALPHABET", "AMZN": "AMAZON",
    "META": "META PLATFORMS", "NVDA": "NVIDIA", "TSLA": "TESLA",
    "JPM": "JPMORGAN", "V": "VISA", "MA": "MASTERCARD", "JNJ": "JOHNSON",
    "UNH": "UNITEDHEALTH", "HD": "HOME DEPOT", "PG": "PROCTER", "KO": "COCA-COLA",
    "PEP": "PEPSICO", "COST": "COSTCO", "MCD": "MCDONALD", "ABBV": "ABBVIE",
    "MRK": "MERCK", "LLY": "ELI LILLY", "AVGO": "BROADCOM", "CRM": "SALESFORCE",
    "ADBE": "ADOBE", "AMD": "ADVANCED MICRO", "CSCO": "CISCO", "ORCL": "ORACLE",
    "INTC": "INTEL", "IBM": "INTERNATIONAL BUSINESS", "INTU": "INTUIT",
    "TXN": "TEXAS INSTRUMENT", "QCOM": "QUALCOMM", "NFLX": "NETFLIX",
    "DIS": "WALT DISNEY", "NKE": "NIKE", "SBUX": "STARBUCKS", "WMT": "WALMART",
    "XOM": "EXXON", "CVX": "CHEVRON", "BAC": "BANK OF AMERICA",
    "WFC": "WELLS FARGO", "GS": "GOLDMAN", "MS": "MORGAN STANLEY",
    "AXP": "AMERICAN EXPRESS", "BLK": "BLACKROCK", "HCA": "HCA HEALTHCARE",
    "CI": "CIGNA", "ELV": "ELEVANCE", "FICO": "FAIR ISAAC", "DXCM": "DEXCOM",
    "ICE": "INTERCONTINENTAL", "BR": "BROADRIDGE", "GE": "GENERAL ELECTRIC",
    "CAT": "CATERPILLAR", "HON": "HONEYWELL", "BA": "BOEING",
    "LMT": "LOCKHEED", "DE": "DEERE", "CHTR": "CHARTER COMM",
}


def _fetch_url(url):
    """Fetch URL with SEC-compliant headers."""
    req = urllib.request.Request(url, headers=_HEADERS)
    return urllib.request.urlopen(req, timeout=15)


def _parse_13f_xml(xml_content):
    """Parse 13F XML into holdings dict keyed by issuer name."""
    holdings = {}
    entries = re.split(r'<(?:\w+:)?infoTable[^>]*>', xml_content)

    for entry in entries[1:]:
        name_m = re.search(r'<(?:\w+:)?nameOfIssuer[^>]*>(.*?)</(?:\w+:)?nameOfIssuer>', entry, re.I)
        val_m = re.search(r'<(?:\w+:)?value[^>]*>(.*?)</(?:\w+:)?value>', entry, re.I)
        sh_m = re.search(r'<(?:\w+:)?sshPrnamt[^>]*>(.*?)</(?:\w+:)?sshPrnamt>', entry, re.I)

        if name_m:
            key = name_m.group(1).upper().strip()
            val = int(val_m.group(1)) if val_m and val_m.group(1).isdigit() else 0
            sh = int(sh_m.group(1)) if sh_m and sh_m.group(1).isdigit() else 0
            if key in holdings:
                holdings[key]["value"] += val
                holdings[key]["shares"] += sh
            else:
                holdings[key] = {"value": val, "shares": sh}

    return holdings


def get_13f_holdings(cik):
    """Get the latest 13F holdings for a CIK. Returns dict with holdings."""
    os.makedirs(CACHE_DIR, exist_ok=True)
    cache_file = os.path.join(CACHE_DIR, f"{cik}.json")

    # Check cache (7 day expiry)
    if os.path.exists(cache_file):
        age = time.time() - os.path.getmtime(cache_file)
        if age < 7 * 86400:
            with open(cache_file) as f:
                return json.load(f)

    holdings = {}
    filing_date = None

    try:
        # Get submissions index
        data = json.loads(_fetch_url(f"https://data.sec.gov/submissions/CIK{cik}.json").read())
        time.sleep(0.2)

        # Find latest 13F-HR
        filings = data["filings"]["recent"]
        idx = next((i for i, f in enumerate(filings["form"]) if f == "13F-HR"), None)
        if idx is None:
            result = {"cik": cik, "filing_date": None, "holdings": {}}
            with open(cache_file, "w") as f:
                json.dump(result, f)
            return result

        accession = filings["accessionNumber"][idx].replace("-", "")
        filing_date = filings["filingDate"][idx]

        # Get filing page HTML
        cik_num = cik.lstrip("0")
        page_url = f"https://www.sec.gov/Archives/edgar/data/{cik_num}/{accession}/"
        time.sleep(0.2)
        html = _fetch_url(page_url).read().decode("utf-8", errors="ignore")

        # Find XML info table (not primary_doc)
        xml_files = re.findall(r'href="([^"]*\.xml)"', html)
        for xf in xml_files:
            if "primary_doc" not in xf:
                xml_url = ("https://www.sec.gov" + xf) if xf.startswith("/") else (page_url + xf)
                time.sleep(0.2)
                xml_content = _fetch_url(xml_url).read().decode("utf-8", errors="ignore")
                holdings = _parse_13f_xml(xml_content)
                break

    except Exception:
        pass

    result = {"cik": cik, "filing_date": filing_date, "holdings": holdings}
    with open(cache_file, "w") as f:
        json.dump(result, f)
    return result


def _ticker_in_holdings(ticker, holdings):
    """Check if ticker's company appears in holdings. Returns match or None."""
    search_terms = [ticker.upper()]
    if ticker in TICKER_13F_MAP:
        search_terms.append(TICKER_13F_MAP[ticker])

    total_value = 0
    total_shares = 0
    found = False

    for holding_name in holdings:
        for term in search_terms:
            if term and len(term) > 2 and term in holding_name:
                total_value += holdings[holding_name].get("value", 0)
                total_shares += holdings[holding_name].get("shares", 0)
                found = True
                break

    return {"value": total_value, "shares": total_shares} if found else None


def get_institutional_data(ticker):
    """Get super investor holdings for a stock."""
    holders = []
    total_value = 0

    for cik, name in SUPER_INVESTORS.items():
        try:
            data = get_13f_holdings(cik)
            if not data or not data.get("holdings"):
                continue
            match = _ticker_in_holdings(ticker, data["holdings"])
            if match:
                holders.append({
                    "investor": name,
                    "value": match["value"],
                    "shares": match["shares"],
                    "filing_date": data.get("filing_date"),
                })
                total_value += match["value"]
        except Exception:
            continue

    return {
        "ticker": ticker,
        "holders": holders,
        "holder_count": len(holders),
        "total_value": total_value,
        "investors_checked": len(SUPER_INVESTORS),
    }


def score_institutional(d: dict) -> tuple:
    """Score based on institutional confirmation.

    0 super investors: 0, 1: 25, 2: 50, 3: 75, 4+: 100
    """
    ticker = d.get("ticker")
    if not ticker:
        return 0, {"error": "no ticker"}

    try:
        inst = get_institutional_data(ticker)
    except Exception as e:
        return 0, {"error": str(e)}

    count = inst["holder_count"]
    score = min(count * 25, 100)
    label = f"{count}/{inst['investors_checked']} super investors"

    return score, {
        "holder_count": count,
        "total_value": inst["total_value"],
        "holders": [h["investor"] for h in inst["holders"]],
        "label": label,
    }

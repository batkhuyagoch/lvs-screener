"""LVS web dashboard — localhost FastAPI reader over the output/ directory.

Run:   uvicorn web_app:app --host 127.0.0.1 --port 8787
Open:  http://127.0.0.1:8787

No database. No auth. Reads scan/backtest JSON on every request.
"""

import glob
import json
import os
from datetime import datetime
from pathlib import Path
from typing import Optional

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.templating import Jinja2Templates
from urllib.parse import urlencode

ROOT = Path(__file__).parent
SCANS_DIR = ROOT / "output" / "scans"
BACKTESTS_DIR = ROOT / "output" / "backtests"
PORTFOLIO_FILE = ROOT / "portfolio.json"

templates = Jinja2Templates(directory=str(ROOT / "web" / "templates"))

app = FastAPI(title="LVS Dashboard", docs_url=None, redoc_url=None)


# ── Filesystem helpers ────────────────────────────────────────────────────────

def _scan_files():
    return sorted(glob.glob(str(SCANS_DIR / "*.json")), reverse=True)


def _backtest_files():
    return sorted(glob.glob(str(BACKTESTS_DIR / "*.json")), reverse=True)


def _scan_id(path: str) -> str:
    return Path(path).stem


def _load_json(path: str):
    with open(path) as f:
        return json.load(f)


def _find_scan(scan_id: str) -> str:
    """Find the scan file matching an id (without .json)."""
    candidate = SCANS_DIR / f"{scan_id}.json"
    if candidate.exists():
        return str(candidate)
    raise HTTPException(status_code=404, detail=f"Scan {scan_id} not found")


def _find_backtest(bt_id: str) -> str:
    candidate = BACKTESTS_DIR / f"{bt_id}.json"
    if candidate.exists():
        return str(candidate)
    raise HTTPException(status_code=404, detail=f"Backtest {bt_id} not found")


def _fmt_timestamp(ts: str) -> str:
    """'scan_20260414_211635' or '20260414_211635' → '2026-04-14 21:16'"""
    try:
        core = ts.replace("scan_", "").replace("honest_backtest_", "").replace("kelly_calibration_", "").replace("backtest_", "").replace("report_", "")
        dt = datetime.strptime(core, "%Y%m%d_%H%M%S")
        return dt.strftime("%Y-%m-%d %H:%M")
    except Exception:
        return ts


# ── Routes ─────────────────────────────────────────────────────────────────────

@app.get("/", response_class=HTMLResponse)
def home(request: Request):
    """Latest scan's top picks with all 9 module scores and Kelly size."""
    scans = _scan_files()
    if not scans:
        return templates.TemplateResponse("empty.html", {
            "request": request,
            "message": "No scans found. Run `python3 scan.py` or `python3 daily_report.py` first.",
        })
    latest = _load_json(scans[0])
    return templates.TemplateResponse("home.html", {
        "request": request,
        "scan": latest,
        "scan_id": _scan_id(scans[0]),
        "timestamp": _fmt_timestamp(latest.get("timestamp", _scan_id(scans[0]))),
        "scan_count": len(scans),
    })


@app.get("/scans", response_class=HTMLResponse)
def scans_list(request: Request):
    """Historical scan index."""
    scans = []
    for path in _scan_files():
        try:
            data = _load_json(path)
            scans.append({
                "id":        _scan_id(path),
                "timestamp": _fmt_timestamp(data.get("timestamp", _scan_id(path))),
                "scanned":   data.get("scanned"),
                "valid":     data.get("valid"),
                "top_count": len(data.get("top", [])),
                "profile":   data.get("investor_type") or "REGIME",
            })
        except Exception:
            continue
    return templates.TemplateResponse("scans.html", {"request": request, "scans": scans})


_SORT_KEYS = {
    "composite": ("composite", True),
    "ticker":    ("ticker", False),
    "price":     ("price", True),
    "size":      ("position_size_pct", True),
    "piotroski": ("piotroski", True),
    "momentum":  ("momentum", True),
    "quality":   ("quality", True),
}


def _sort_picks(picks, sort: str):
    """Sort picks by a sort key with optional leading '-' for descending.

    Unknown/malformed sort keys fall back to descending composite.
    """
    desc = sort.startswith("-")
    key = sort[1:] if desc else sort
    if key not in _SORT_KEYS:
        key, default_desc = "composite", True
        desc = True
    else:
        _, default_desc = _SORT_KEYS[key]
    field = _SORT_KEYS[key][0]

    def _keyfn(p):
        v = p.get(field)
        if v is None:
            return (1, 0) if default_desc else (1, "")
        return (0, v)

    return sorted(picks, key=_keyfn, reverse=desc)


@app.get("/scan/{scan_id}", response_class=HTMLResponse)
def scan_detail(
    request: Request,
    scan_id: str,
    page: int = Query(1, ge=1),
    per_page: int = Query(100, ge=10, le=500),
    sort: str = Query("-composite"),
    sector: Optional[str] = Query(None),
):
    path = _find_scan(scan_id)
    data = _load_json(path)

    all_picks = list(data.get("all") or [])
    sectors_available = sorted({p.get("sector") for p in all_picks if p.get("sector")})

    filtered = all_picks
    if sector:
        filtered = [p for p in filtered if p.get("sector") == sector]
    sorted_picks = _sort_picks(filtered, sort)

    total = len(sorted_picks)
    pages = max(1, (total + per_page - 1) // per_page)
    page = min(page, pages)
    start = (page - 1) * per_page
    end = start + per_page
    page_picks = sorted_picks[start:end]

    def _pager(p: int) -> str:
        q = {"page": p, "per_page": per_page, "sort": sort}
        if sector:
            q["sector"] = sector
        return f"/scan/{scan_id}?{urlencode(q)}"

    def _sort_url(key: str) -> str:
        current = sort
        new = f"-{key}" if current != f"-{key}" else key
        q = {"page": 1, "per_page": per_page, "sort": new}
        if sector:
            q["sector"] = sector
        return f"/scan/{scan_id}?{urlencode(q)}"

    return templates.TemplateResponse("scan_detail.html", {
        "request": request,
        "scan": data,
        "scan_id": scan_id,
        "timestamp": _fmt_timestamp(data.get("timestamp", scan_id)),
        "page_picks": page_picks,
        "page": page,
        "pages": pages,
        "per_page": per_page,
        "total": total,
        "sort": sort,
        "sector": sector or "",
        "sectors_available": sectors_available,
        "start_index": start,
        "pager_url": _pager,
        "sort_url": _sort_url,
    })


@app.get("/backtests", response_class=HTMLResponse)
def backtests_list(request: Request):
    items = []
    for path in _backtest_files():
        try:
            data = _load_json(path)
            summary = data.get("summary", {}) if isinstance(data, dict) else {}
            items.append({
                "id":        _scan_id(path),
                "timestamp": _fmt_timestamp(_scan_id(path)),
                "kind":      _bt_kind(_scan_id(path)),
                "n":         summary.get("n") or summary.get("periods") or 0,
                "win_rate":  _coerce_win_rate(summary.get("win_rate")),
                "avg_ret":   summary.get("avg_ret") or summary.get("conv_return_pct"),
                "alpha":     summary.get("conv_alpha"),
            })
        except Exception:
            continue
    return templates.TemplateResponse("backtests.html", {"request": request, "items": items})


@app.get("/backtest/{bt_id}", response_class=HTMLResponse)
def backtest_detail(request: Request, bt_id: str):
    path = _find_backtest(bt_id)
    data = _load_json(path)
    return templates.TemplateResponse("backtest_detail.html", {
        "request": request,
        "bt": data,
        "bt_id": bt_id,
        "timestamp": _fmt_timestamp(bt_id),
        "kind": _bt_kind(bt_id),
    })


@app.get("/sectors", response_class=HTMLResponse)
def sectors(request: Request):
    """Live sector leaderboard — 60-day RS vs SPX."""
    try:
        from lvs.sector_rotation import rank_sectors
        ranked = rank_sectors()
    except Exception as e:
        ranked = []
        error = str(e)
    else:
        error = None
    return templates.TemplateResponse("sectors.html", {
        "request": request, "ranked": ranked, "error": error,
    })


@app.get("/portfolio", response_class=HTMLResponse)
def portfolio(request: Request):
    if not PORTFOLIO_FILE.exists():
        return templates.TemplateResponse("empty.html", {
            "request": request,
            "message": "No portfolio.json found. Create one with {ticker, entry_price, entry_date, investor_type} entries to see exit signals.",
        })
    positions = _load_json(str(PORTFOLIO_FILE))
    # Compute exit signals live
    try:
        from lvs.exit_signal import check_portfolio
        results = check_portfolio(positions)
    except Exception as e:
        results = []
        error = str(e)
    else:
        error = None
    return templates.TemplateResponse("portfolio.html", {
        "request": request, "positions": positions, "results": results, "error": error,
    })


@app.get("/api/summary", response_class=JSONResponse)
def api_summary():
    """Lightweight JSON summary for external tools."""
    scans = _scan_files()
    bts = _backtest_files()
    return {
        "latest_scan":     _scan_id(scans[0]) if scans else None,
        "latest_backtest": _scan_id(bts[0]) if bts else None,
        "scan_count":      len(scans),
        "backtest_count":  len(bts),
    }


# ── Utilities ─────────────────────────────────────────────────────────────────

def _coerce_win_rate(v):
    """Accept 0.571 (calibrate_kelly) or '3/7' (strategy). Return float or None."""
    if v is None:
        return None
    if isinstance(v, (int, float)):
        return float(v)
    if isinstance(v, str) and "/" in v:
        try:
            num, den = v.split("/", 1)
            num, den = float(num), float(den)
            return num / den if den > 0 else None
        except Exception:
            return None
    return None


def _bt_kind(bt_id: str) -> str:
    if "kelly_calibration" in bt_id:
        return "Kelly calibration"
    if "honest_backtest" in bt_id:
        return "Honest backtest"
    if "backtest" in bt_id:
        return "Backtest"
    return "Other"


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="127.0.0.1", port=8787)

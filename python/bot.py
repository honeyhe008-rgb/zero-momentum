"""Zero Momentum: steady spot crypto bot for predicted.gg (paper only).

Strategy: small long/flat spot exposure (BTC/ETH/SOL) gated by a slow EMA
trend filter on Kraken public prices. Gamma=10 MPPM heavily penalises
variance, so exposure is capped at ~30% of equity, no leverage, no perps.
Orders are tagged mf1.<commit8>.<n> for the make.fun race.
Env: CT_API_KEY (required, never commit), COMMIT8 (submitted commit prefix).
"""
import json, os, time, urllib.request
from pathlib import Path

API = "https://api.predicted.gg"
KEY = os.environ["CT_API_KEY"]
COMMIT8 = os.environ.get("COMMIT8", "00000000")
STATE = Path(__file__).with_name("state.json")
SYMBOLS = {"BTC-USD": ("XXBTZUSD", 0.15), "ETH-USD": ("XETHZUSD", 0.10), "SOL-USD": ("SOLUSD", 0.05)}
MAX_ORDER_FRACTION = 0.25  # race rule: single open/add <= 25% of equity
MIN_TRADE_USD = 200.0      # ignore dust rebalances that only add variance/fees

def req(method, path, payload=None, base=API, auth=True):
    r = urllib.request.Request(base + path, method=method,
        data=json.dumps(payload).encode() if payload else None,
        headers={"Content-Type": "application/json", "User-Agent": "zero-momentum",
                 **({"Authorization": f"Bearer {KEY}"} if auth else {})})
    with urllib.request.urlopen(r, timeout=30) as resp:
        return json.loads(resp.read())

def price(pair):
    d = req("GET", f"/0/public/Ticker?pair={pair}", base="https://api.kraken.com", auth=False)
    return float(next(iter(d["result"].values()))["c"][0])

def load():
    return json.loads(STATE.read_text()) if STATE.exists() else {"n": 0, "ema": {}}

def order(state, symbol, side, qty):
    state["n"] += 1
    body = {"client_order_id": f"mf1.{COMMIT8}.{state['n']}", "symbol": symbol,
            "asset_class": "crypto", "side": side, "qty": f"{qty:.8f}".rstrip("0"),
            "type": "market", "time_in_force": "gtc"}
    print(symbol, side, body["qty"], req("POST", "/v1/orders", body)["order"]["status"])

def tick():
    state = load()
    acct = req("GET", "/v1/account"); equity = float(acct["equity"])
    pos = {p["symbol"]: float(p["qty"]) for p in req("GET", "/v1/positions")["items"]}
    for sym, (pair, weight) in SYMBOLS.items():
        px = price(pair)
        ema = state["ema"].get(sym, px)
        ema = ema + (px - ema) * 0.02  # slow trend filter
        state["ema"][sym] = ema
        target = equity * weight / px if px >= ema * 0.98 else 0.0
        held = pos.get(sym, 0.0); diff = target - held
        if abs(diff) * px > max(MIN_TRADE_USD, equity * 0.01):  # only meaningful rebalances
            capped = min(abs(diff), equity * MAX_ORDER_FRACTION / px)
            order(state, sym, "buy" if diff > 0 else "sell", capped)
    STATE.write_text(json.dumps(state))

if __name__ == "__main__":
    while True:
        try: tick()
        except Exception as e: print("tick error", e)
        time.sleep(3600)  # hourly check, trades only on real deviation

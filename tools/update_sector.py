"""Data for Puccetti Capital Research: listed companies in data-centre cooling water.

Reads  data/sector.json  (written by hand: profiles, views, hypotheses)
Writes data/live.json    prices, financial statements, managers, holders, analysts, news
       data/weekly.json  one entry per week: returns and the state of each hypothesis

Source: Yahoo Finance through yfinance. A field that fails keeps its previous value.
Run: python tools/update_sector.py   (GitHub Actions runs it every weekday)
"""
import json, math, os, sys, time
from datetime import date, timedelta
import pandas as pd
import yfinance as yf

ROOT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data")
FX = {"US": "USD", "SW": "CHF", "ST": "SEK", "T": "JPY", "NS": "INR"}  # exchange suffix -> currency; euro exchanges need no rate
SPX = "^SP500TR"  # total return, so dividends count on both sides


def load(name, default):
    try:
        with open(os.path.join(ROOT, name), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def save(name, obj):
    path = os.path.join(ROOT, name)
    with open(path + ".tmp", "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    os.replace(path + ".tmp", path)


def num(v, nd=4):
    try:
        v = float(v)
    except (TypeError, ValueError):
        return None
    return round(v, nd) if math.isfinite(v) else None


def history(ticker):
    """(raw closes, closes adjusted for dividends and splits)"""
    df = yf.Ticker(ticker).history(period="max", interval="1d", auto_adjust=False).dropna(subset=["Close"])
    if df.empty:
        raise RuntimeError("no prices for " + ticker)
    df.index = df.index.tz_localize(None).normalize()
    return df["Close"], df["Adj Close"]


def since(s, day):
    """Return since the last close on or before `day`."""
    past = s[s.index <= pd.Timestamp(day)]
    return num(s.iloc[-1] / past.iloc[-1] - 1, 5) if len(past) else None


def monthly_eur(adj, fx):
    """Month-end value in euros since 2005, dividends reinvested: the simulator buys and sells with this."""
    s = adj[adj.index >= "2004-12-01"]
    if fx is not None:
        rate = fx.reindex(s.index.union(fx.index)).ffill().reindex(s.index)
        s = (s / rate).dropna()
    s = s.groupby(s.index.to_period("M")).tail(1)
    return [[d.strftime("%Y-%m-%d"), float(f"{v:.6g}")] for d, v in s.items()]


def thin(s):
    """Daily for one year, weekly for the four years before."""
    s = s[s.index > s.index[-1] - pd.Timedelta(days=5 * 366)]
    cut = s.index[-1] - pd.Timedelta(days=370)
    old = s[s.index <= cut]
    old = old.groupby(old.index.to_period("W")).tail(1)
    return [[d.strftime("%Y-%m-%d"), num(v)] for d, v in pd.concat([old, s[s.index > cut]]).items()]


def line(df, col, *names):
    for n in names:
        if df is not None and n in df.index:
            return num(df.loc[n, col], 3)
    return None


def statements(tk):
    inc, cf, bs = tk.income_stmt, tk.cashflow, tk.balance_sheet
    out = []
    for c in sorted(inc.columns):
        rev = line(inc, c, "Total Revenue")
        if rev is None:
            continue
        g = lambda df, *n: line(df, c, *n) if df is not None and c in df.columns else None
        m = lambda v: None if v is None else round(v / 1e6, 1)
        out.append({"y": c.year, "rev": m(rev), "op": m(g(inc, "Operating Income")), "ni": m(g(inc, "Net Income")),
                    "eps": g(inc, "Diluted EPS"), "fcf": m(g(cf, "Free Cash Flow")), "ebitda": m(g(inc, "EBITDA", "Normalized EBITDA")), "capex": m(g(cf, "Capital Expenditure")), "debt": m(g(bs, "Total Debt")),
                    "cash": m(g(bs, "Cash And Cash Equivalents")), "eq": m(g(bs, "Stockholders Equity"))})
    return out


def company(c, old, start, rates):
    tk, r = yf.Ticker(c["y"]), dict(old)
    raw, adj = history(c["y"])
    r["e"] = monthly_eur(adj, rates[c["y"].rpartition(".")[2] if "." in c["y"] else "US"])
    last = adj.index[-1]
    r.update(p=num(raw.iloc[-1]), d=last.strftime("%Y-%m-%d"), r1d=num(raw.iloc[-1] / raw.iloc[-2] - 1, 5),
             r1w=since(adj, last - timedelta(days=7)), r1m=since(adj, last - timedelta(days=30)), rytd=since(adj, date(last.year - 1, 12, 31)),
             r1y=since(adj, last - timedelta(days=365)), r5y=since(adj, last - timedelta(days=5 * 365)), rs=since(adj, start), h=thin(adj))

    def part(name, fn):
        try:
            got = fn()
            if got:
                r.update(got)
        except Exception as e:  # one missing block must not stop the others
            print(f"  {c['t']} {name}: {str(e)[:120]}", flush=True)

    def info():
        i = tk.info or {}
        got = {"cur": i.get("currency"), "mcap": num(i.get("marketCap"), 0), "emp": i.get("fullTimeEmployees"), "pe": num(i.get("trailingPE"), 1),
               "fpe": num(i.get("forwardPE"), 1), "yld": num(i.get("dividendYield"), 2), "beta": num(i.get("beta"), 2), "pb": num(i.get("priceToBook"), 1), "eve": num(i.get("enterpriseToEbitda"), 1),
               "hi": num(i.get("fiftyTwoWeekHigh")), "lo": num(i.get("fiftyTwoWeekLow")),
               "tl": num(i.get("targetLowPrice")), "tm": num(i.get("targetMedianPrice")), "th": num(i.get("targetHighPrice")),
               "na": i.get("numberOfAnalystOpinions"), "rec": i.get("recommendationKey"),
               "people": [[o.get("name"), o.get("title")] for o in (i.get("companyOfficers") or [])[:8] if o.get("name")]}
        return {k: v for k, v in got.items() if v not in (None, [])}

    def recs():
        row = tk.recommendations.iloc[0]
        return {"votes": [int(row[k]) for k in ("strongBuy", "buy", "hold", "sell", "strongSell")]}

    def holders():
        df = tk.institutional_holders
        return {"holders": [[str(x["Holder"]), num(x["pctHeld"], 4)] for _, x in df.head(5).iterrows()]}

    def news():
        out = []
        for n in tk.news or []:
            k = n.get("content") or {}
            url = (k.get("canonicalUrl") or {}).get("url") or ""
            if k.get("title") and url.startswith("https://"):
                out.append([k["title"], url, (k.get("provider") or {}).get("displayName") or "", (k.get("pubDate") or "")[:10]])
        return {"news": out[:6]}

    def next_results():
        days = [str(d) for d in (tk.calendar or {}).get("Earnings Date", []) if str(d) >= date.today().isoformat()]
        return {"next": days[0]} if days else None

    r.pop("next", None)
    for name, fn in (("info", info), ("statements", lambda: {"fin": statements(tk)}), ("votes", recs), ("holders", holders), ("news", news), ("calendar", next_results)):
        part(name, fn)
        time.sleep(0.5)
    return r


def judge(h, rs, basket, spx):
    """Weekly state of a measurable hypothesis; a gap under one point is too close to call."""
    avg = lambda ts: sum(rs[t] for t in ts) / len(ts) if all(rs.get(t) is not None for t in ts) else None
    if h["kind"] == "basket":
        a, b = basket, spx
    elif h["kind"] == "pair":
        a, b = avg(h["a"]), avg(h["b"])
    else:
        a, b = rs.get(h["co"]), basket
    if a is None or b is None:
        return None
    gap = (a - b) * h["sign"]
    over = date.today().isoformat() >= h["due"]
    word = "Too close" if abs(gap) < 0.01 else ("Confirmed" if over else "On track") if gap > 0 else ("Rejected" if over else "Against us")
    return {"id": h["id"], "state": word, "gap": num(a - b, 4)}


def main():
    sec, old, week = load("sector.json", None), load("live.json", {}), load("weekly.json", {"weeks": []})
    if not sec:
        sys.exit("data/sector.json is missing or not valid")
    rates = {"PA": None, "HE": None}
    for suffix, cur in FX.items():
        rates[suffix] = history(f"EUR{cur}=X")[0]
    live, ok = {}, 0
    for c in sec["companies"]:
        prev = old.get("co", {}).get(c["t"], {})
        try:
            live[c["t"]] = company(c, prev, sec["start"], rates)
            ok += 1
        except Exception as e:
            print(f"{c['t']}: kept previous data ({str(e)[:160]})", flush=True)
            live[c["t"]] = prev
    if not ok:
        sys.exit("No company could be updated")
    try:
        _, s = history(SPX)
        spx = {"e": monthly_eur(s, rates["US"]), "rs": since(s, sec["start"]), "r1w": since(s, s.index[-1] - timedelta(days=7))}
    except Exception as e:
        print("S&P 500 failed:", str(e)[:160])
        spx = old.get("spx", {})

    bench = dict(old.get("bench", {}))
    for ix in sec["indices"]:
        try:
            _, s = history(ix["y"])
            last = s.index[-1]
            bench[ix["n"]] = {"d": last.strftime("%Y-%m-%d"), "p": num(s.iloc[-1], 2), "rytd": since(s, date(last.year - 1, 12, 31)), "r1y": since(s, last - timedelta(days=365))}
        except Exception as e:
            print(f"{ix['n']}: kept previous data ({str(e)[:120]})", flush=True)

    # A basket is only an average of the same companies: no number if one is missing
    mean = lambda k: num(sum(v[k] for v in live.values()) / len(live), 5) if all(v.get(k) is not None for v in live.values()) else None
    rs = {t: v.get("rs") for t, v in live.items()}
    basket = {"rs": mean("rs"), "r1w": mean("r1w"), "r1y": mean("r1y")}
    checks = [j for j in (judge(h, rs, basket["rs"], spx.get("rs")) for h in sec["hyp"] if h["kind"] != "manual") if j]
    today = date.today()
    save("live.json", {"updated": today.isoformat(), "co": live, "spx": spx, "basket": basket, "bench": bench, "checks": checks})

    # One entry per ISO week, rewritten until the week ends; the first counts from the first full week
    if today.isoformat() > sec["start"]:
        y, w, _ = today.isocalendar()
        key = f"{y}-W{w:02d}"
        entry = {"w": key, "d": today.isoformat(), "ret": {t: v.get("r1w") for t, v in live.items()}, "basket": basket["r1w"], "spx": spx.get("r1w"),
                 "target": {t: v.get("tm") for t, v in live.items()}, "checks": checks}
        week["weeks"] = [entry] + [e for e in week.get("weeks", []) if e["w"] != key]
        week["weeks"] = week["weeks"][:156]
        save("weekly.json", week)
    print(f"updated {ok} of {len(sec['companies'])} companies")


if __name__ == "__main__":
    main()

"""Motor de simulación del reporte del 2026-10-03 (lib.py + mgmt de a4.py/a6.py), generalizado a cualquier dirección."""
import os, sys, pickle
import numpy as np

WT = "/home/jorgecg/projects/trading/blast_master/.claude/worktrees/sad-grothendieck-8cac1f"
sys.path.insert(0, WT)
os.environ.setdefault("ACCOUNTS_DATA_DIR", "/home/jorgecg/projects/trading/blast_master/.data")
from cli.main import determine_market_bias, get_dir_val, get_str_val
from core.math_engine import calculate_edge_score

RR = 2.2
BIG = 10 ** 9
D = pickle.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "dataset.pkl"), "rb"))
CASES = D["cases"]
REAL = D["real"]


def first(mask):
    w = np.flatnonzero(mask)
    return w[0] if len(w) else BIG


def normalized(c, d):
    """Precios normalizados a long para la dirección d. Objetivo = nivel del lado de d; stop = el contrario."""
    if d > 0:
        s, tp, sl, H, L = c["S"], c["upper"], c["lower"], c["H"], c["L"]
    else:
        s, tp, sl, H, L = -c["S"], -c["lower"], -c["upper"], -c["L"], -c["H"]
    e = (tp + RR * sl) / (1 + RR)
    return dict(s=s, tp=tp, sl=sl, e=e, H=H, L=L)


def mgmt(o, f, part=None):
    """mgmt() del reporte (a4.py, con el arreglo de q_mgmt/a6 para 'sin gestión'). None = sin llenar o abierto."""
    s = o["s"]; e = min(s - f * (s - o["e"]), s); sl = o["sl"]; tp = evp = o["tp"]; H, L = o["H"], o["L"]
    if e < s:
        i = first((L <= e) | (H >= evp))
        if i == BIG or H[i] >= evp:
            return None
        if L[i] <= sl:
            return -1.0
        i0 = i + 1
    else:
        i0 = 0
    risk = e - sl
    h, l = H[i0:], L[i0:]
    if not part:
        a, b = first(l <= sl), first(h >= tp)
        return None if min(a, b) == BIG else (-1.0 if a <= b else (tp - e) / risk)
    trig = e + part * risk
    a, b, t = first(l <= sl), first(h >= tp), first(h >= trig)
    if min(a, b, t) == BIG:
        return None
    if a <= t and a <= b:
        return -1.0
    if b < t:
        return (tp - e) / risk
    if b == t:
        return (tp - e) / risk
    locked, rest = 0.5 * part, 0.5
    h2, l2 = h[t + 1:], l[t + 1:]
    a2, b2 = first(l2 <= e), first(h2 >= tp)
    if min(a2, b2) == BIG:
        return None
    return locked + (rest * (tp - e) / risk if b2 < a2 else 0.0)


def is_past(c, d):
    o = normalized(c, d)
    return o["s"] <= o["e"]


METHODS = {
    "E puro": lambda o: mgmt(o, 1.0) if o["s"] > o["e"] else None,   # solo los llenados por retroceso a E
    "Solo structural entry (A)": lambda o: mgmt(o, 1.0),
    "Market al analizar": lambda o: mgmt(o, 0.0),
    "Reglas 1 + 2": lambda o: mgmt(o, 0.5, part=1.0),
}


# ---------------------------------------------------------------------------- edge y selectores

def layer_value(direction, strength):
    return get_dir_val(direction) * get_str_val(strength)


def edge_dir(c, x0=None, x2=None):
    xs = [layer_value(*c["layers"].get(f"P{k}", (None, None))) for k in range(5)]
    if x0 is not None:
        xs[0] = x0
    if x2 is not None:
        xs[2] = x2
    b = determine_market_bias(calculate_edge_score(*xs))
    return 1 if b == "Bullish" else -1 if b == "Bearish" else 0


def o2_x0(c):
    return c["o2_dir"] * get_str_val(c["o2_strength"])


def h1_case(c):
    return c["op_p0"] != 0 and c["o2_dir"] == 0


def h2_case(c):
    return c["op_p0"] != 0 and c["op_p0"] != c["thesis"]


SELECTORS = {
    "Tesis (todos los análisis)": lambda c: c["thesis"],
    "Edge real (como operás hoy)": lambda c: edge_dir(c),
    "O2-v1.0 solo (decisión principal)": lambda c: c["o2_dir"],
    "O2-v1.0 como filtro de la tesis": lambda c: c["thesis"] if c["o2_dir"] == c["thesis"] else 0,
    "Edge con regla H1": lambda c: edge_dir(c, x0=0) if h1_case(c) else edge_dir(c),
    "Edge con regla H2": lambda c: edge_dir(c, x0=0) if h2_case(c) else edge_dir(c),
    "Edge con reglas H1 + H2": lambda c: edge_dir(c, x0=0) if (h1_case(c) or h2_case(c)) else edge_dir(c),
    "Edge H3a (P0 sistemático)": lambda c: edge_dir(c, x0=o2_x0(c)),
    "Edge H3b (P0 + P2 sistemáticos)": lambda c: edge_dir(c, x0=o2_x0(c), x2=c["d600"] if c["d600"] is not None else 0.0),
    "Casos H1 (tu P0, sistema sin opinión)": lambda c: c["op_p0"] if h1_case(c) else 0,
    "Casos H2 (tu P0 contra tu tesis)": lambda c: c["op_p0"] if h2_case(c) else 0,
    "P0 del operador solo": lambda c: c["op_p0"],
}


def sim(cases, selector, method):
    """Lista (por análisis, en orden de ancla) de R o None. Sin opinión => None (0 R en el total)."""
    out = []
    for c in cases:
        d = selector(c)
        out.append(None if d == 0 else METHODS[method](normalized(c, d)))
    return out


# ---------------------------------------------------------------------------- trades reales

REAL_BY_ID = {}
for t in REAL:
    REAL_BY_ID.setdefault(t["trade_id"], []).append(t)


def real_for(cases, selector):
    """R real de las ejecuciones cuya dirección coincide con la del selector. Lista por análisis (suma) o None."""
    out, trades = [], []
    for c in cases:
        d = selector(c)
        ts = [t for t in REAL_BY_ID.get(c["id"], []) if d != 0 and t["direction"] == d]
        trades += [t["R"] for t in ts]
        out.append(sum(t["R"] for t in ts) if ts else None)
    return out, trades


# ---------------------------------------------------------------------------- estadística

def stats(values, n_an, boot=4000, seed=0):
    x = np.array([v for v in values if v is not None], dtype=float)
    n = len(x)
    if n == 0:
        return dict(n=0, tot=0.0, per_an=0.0)
    w, l = x[x > 0], x[x < 0]
    cum = np.cumsum(x)
    dd = float(np.max(np.maximum.accumulate(np.concatenate([[0], cum]))[1:] - cum))
    bs = np.random.default_rng(seed).choice(x, (boot, n)).mean(1)
    return dict(n=n, wins=int(len(w)), be=int(np.sum(x == 0)), losses=int(len(l)), wr=len(w) / n, exp=x.mean(),
                lo=float(np.percentile(bs, 2.5)), hi=float(np.percentile(bs, 97.5)), tot=float(x.sum()),
                pf=float(w.sum() / -l.sum()) if len(l) else float("inf"), dd=dd, per_an=float(x.sum() / n_an))


def paired_delta(a, b, boot=4000, seed=1):
    """IC 95% bootstrap (por análisis) de la diferencia de R total entre dos listas alineadas (None = 0)."""
    x = np.array([(0.0 if u is None else u) - (0.0 if v is None else v) for u, v in zip(a, b)])
    bs = np.random.default_rng(seed).choice(x, (boot, len(x))).sum(1)
    return float(x.sum()), float(np.percentile(bs, 2.5)), float(np.percentile(bs, 97.5))

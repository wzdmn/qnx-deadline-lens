#!/usr/bin/env python3
"""QNX Deadline Lens - host-side deadline/jitter analyzer for QNX 8.0 logs.

Stdlib only. Parses (a) tracelogger/System-Profiler-like CSV exports and
(b) slog2info-like text lines carrying key=value timing markers, then reports
per-thread period jitter, worst-case latency, deadline misses and suspected
priority inversion as a self-contained HTML report (inline SVG, no JS deps).

Honesty note: this is a HOST tool. It analyzes logs captured from QNX
software; it does not itself run on QNX. Bundled samples are SYNTHETIC.
QNX priorities: higher number = more important (1..255).
"""
from __future__ import annotations
import argparse, csv, html, json, math, re, statistics, sys
from collections import defaultdict, deque
from dataclasses import dataclass, field, asdict
from pathlib import Path

KINDS = {"release","start","finish","lock_acquire","lock_wait","lock_release"}
ALIASES = {"wake":"release","wakeup":"release","begin":"start","end":"finish",
           "done":"finish","acquire":"lock_acquire","wait":"lock_wait",
           "release_lock":"lock_release","unlock":"lock_release"}

@dataclass
class Event:
    t_ns: int; thread: str; kind: str
    priority: int | None = None; resource: str = ""
    period_us: float | None = None; deadline_us: float | None = None
    source: str = ""

def _kind(s: str) -> str:
    k = s.strip().lower().replace("-","_").replace(" ","_")
    return ALIASES.get(k, k)

def _f(v):
    try: return float(v) if v not in (None,"") else None
    except ValueError: return None

def parse_csv(text: str, source="") -> list[Event]:
    rows = list(csv.DictReader([l for l in text.splitlines() if l.strip() and not l.startswith("#")]))
    out = []
    for r in rows:
        r = {(k or "").strip().lower(): (v or "").strip() for k,v in r.items()}
        t = None
        for col, mult in (("timestamp_ns",1),("time_ns",1),("timens",1),
                          ("timestamp_us",1_000),("timestamp_ms",1_000_000),
                          ("timestamp_s",1_000_000_000),("time",1)):
            if r.get(col):
                v = _f(r[col]);  t = int(v*mult) if v is not None else None; break
        thread = r.get("thread") or r.get("ownerfullname") or r.get("owner") or r.get("name") or ""
        kind = _kind(r.get("event") or r.get("kind") or r.get("codename") or "")
        if t is None or not thread or kind not in KINDS: continue
        prio = _f(r.get("priority") or r.get("prio"))
        out.append(Event(t, thread, kind, int(prio) if prio is not None else None,
                         r.get("resource",""), _f(r.get("period_us")), _f(r.get("deadline_us")), source))
    return out

KV = re.compile(r"(\w+)=([^\s]+)")
TS = re.compile(r"(\d{2}):(\d{2}):(\d{2})(?:\.(\d{1,9}))?")
def parse_slog(text: str, source="") -> list[Event]:
    """slog2info-like lines, e.g.:
    Dec 12 08:00:01.010000 sensor[101:1] prio=40 event=release period_us=10000 deadline_us=8000
    Also accepts t_ns=<int> thread=<name> event=<kind> ... (preferred: exact)."""
    out = []
    for line in text.splitlines():
        if not line.strip() or line.lstrip().startswith("#"): continue
        kv = dict(KV.findall(line))
        kind = _kind(kv.get("event",""))
        if kind not in KINDS: continue
        if "t_ns" in kv: t = int(float(kv["t_ns"]))
        elif "t_us" in kv: t = int(float(kv["t_us"])*1000)
        else:
            m = TS.search(line)
            if not m: continue
            frac = (m.group(4) or "0").ljust(9,"0")
            t = ((int(m.group(1))*3600+int(m.group(2))*60+int(m.group(3)))*10**9 + int(frac))
        thread = kv.get("thread","")
        if not thread:
            m = re.search(r"\s([A-Za-z_][\w.-]*)\[\d+:\d+\]", line)
            thread = m.group(1) if m else "unknown"
        prio = _f(kv.get("prio") or kv.get("priority"))
        out.append(Event(t, thread, kind, int(prio) if prio is not None else None,
                         kv.get("resource",""), _f(kv.get("period_us")), _f(kv.get("deadline_us")), source))
    return out

def parse_text(text: str, source="") -> list[Event]:
    head = "\n".join(text.splitlines()[:5]).lower()
    if "," in head and ("timestamp" in head or "timens" in head): return parse_csv(text, source)
    return parse_slog(text, source)

def pct(vals, p):
    if not vals: return None
    s = sorted(vals); k = (len(s)-1)*p/100; lo, hi = math.floor(k), math.ceil(k)
    return s[int(k)] if lo == hi else s[lo]*(hi-k)+s[hi]*(k-lo)

@dataclass
class ThreadStats:
    thread: str; priority: int | None; jobs: int
    nominal_period_us: float | None; period_mean_us: float | None
    period_min_us: float | None; period_max_us: float | None
    jitter_us: float | None            # max-min inter-release period
    max_deviation_us: float | None     # max |period - nominal|
    latency_mean_us: float | None; latency_p95_us: float | None
    latency_worst_us: float | None; deadline_us: float | None
    misses: list = field(default_factory=list)  # {t_ns, latency_us, over_us}

def analyze(events: list[Event], default_deadline_us=None) -> dict:
    events = sorted(events, key=lambda e: e.t_ns)
    by = defaultdict(list)
    for e in events: by[e.thread].append(e)
    threads = []
    for name, evs in sorted(by.items()):
        prios = [e.priority for e in evs if e.priority is not None]
        releases = [e for e in evs if e.kind == "release"]
        periods = [(b.t_ns-a.t_ns)/1000 for a,b in zip(releases, releases[1:])]
        declared = next((e.period_us for e in evs if e.period_us), None)
        nominal = declared or (statistics.median(periods) if periods else None)
        deadline = next((e.deadline_us for e in evs if e.deadline_us), None) or default_deadline_us
        # FIFO pairing release -> finish = response latency
        pending, lat, misses = deque(), [], []
        for e in evs:
            if e.kind == "release": pending.append(e)
            elif e.kind == "finish" and pending:
                rel = pending.popleft(); l = (e.t_ns-rel.t_ns)/1000; lat.append(l)
                d = e.deadline_us or rel.deadline_us or deadline
                if d and l > d:
                    misses.append({"t_ns": rel.t_ns, "latency_us": round(l,1),
                                   "deadline_us": d, "over_us": round(l-d,1)})
        threads.append(ThreadStats(
            name, max(prios) if prios else None, len(lat), nominal,
            round(statistics.mean(periods),1) if periods else None,
            round(min(periods),1) if periods else None,
            round(max(periods),1) if periods else None,
            round(max(periods)-min(periods),1) if periods else None,
            round(max(abs(p-nominal) for p in periods),1) if periods and nominal else None,
            round(statistics.mean(lat),1) if lat else None,
            round(pct(lat,95),1) if lat else None,
            round(max(lat),1) if lat else None, deadline, misses))
    return {"events": len(events), "threads": [asdict(t) for t in threads],
            "inversions": find_inversions(events),
            "total_misses": sum(len(t.misses) for t in threads),
            "span_ms": round((events[-1].t_ns-events[0].t_ns)/1e6,1) if events else 0}

def find_inversions(events: list[Event]) -> list[dict]:
    """Suspected priority inversion: a higher-priority thread waits on a
    resource held by a lower-priority thread (QNX: bigger number wins).
    'Suspected' because priority inheritance/ceiling may already bound it -
    the report says so instead of over-claiming."""
    holds, waits, out = {}, {}, []   # resource -> (thread,prio,t) ; (thread,resource)->(prio,t)
    prio_of = {}
    for e in sorted(events, key=lambda x: x.t_ns):
        if e.priority is not None: prio_of[e.thread] = e.priority
        if e.kind == "lock_acquire" and e.resource:
            holds[e.resource] = (e.thread, e.priority if e.priority is not None else prio_of.get(e.thread), e.t_ns)
        elif e.kind == "lock_wait" and e.resource:
            waits[(e.thread, e.resource)] = (e.priority if e.priority is not None else prio_of.get(e.thread), e.t_ns)
        elif e.kind == "lock_release" and e.resource:
            holder = holds.pop(e.resource, None)
            if not holder: continue
            h_thread, h_prio, h_t = holder
            for (w_thread, res), (w_prio, w_t) in list(waits.items()):
                if res != e.resource or w_thread == h_thread: continue
                if h_prio is not None and w_prio is not None and w_prio > h_prio and w_t < e.t_ns:
                    out.append({"resource": res, "holder": h_thread, "holder_priority": h_prio,
                                "waiter": w_thread, "waiter_priority": w_prio,
                                "wait_start_ns": w_t, "released_ns": e.t_ns,
                                "blocked_us": round((e.t_ns-max(w_t,h_t))/1000,1)})
                    del waits[(w_thread,res)]
    return sorted(out, key=lambda x: -x["blocked_us"])

# ---------- HTML report (self-contained, inline SVG) ----------
def _bars(items, unit, color):
    if not items: return "<p>No data.</p>"
    mx = max(v for _,v in items) or 1; W,H,bh = 720, 28*len(items)+30, 18
    s = [f'<svg viewBox="0 0 {W} {H}" width="100%" role="img">']
    for i,(label,v) in enumerate(items):
        y = 10+i*28; w = max(2,(W-300)*v/mx)
        s.append(f'<text x="0" y="{y+13}" font-size="12">{html.escape(label)}</text>'
                 f'<rect x="190" y="{y}" width="{w:.0f}" height="{bh}" rx="3" fill="{color}"/>'
                 f'<text x="{196+w:.0f}" y="{y+13}" font-size="12">{v:g} {unit}</text>')
    return "".join(s)+"</svg>"

def render_html(result: dict, title="QNX Deadline Lens report", synthetic=False) -> str:
    th = result["threads"]; inv = result["inversions"]
    verdict = ("🔴 Deadline misses found" if result["total_misses"] else
               "🟡 No misses, but suspected priority inversion" if inv else
               "🟢 No deadline misses or suspected inversions in this log")
    rows = "".join(
        f"<tr><td>{html.escape(t['thread'])}</td><td>{t['priority']}</td><td>{t['jobs']}</td>"
        f"<td>{t['nominal_period_us']}</td><td>{t['jitter_us']}</td><td>{t['max_deviation_us']}</td>"
        f"<td>{t['latency_mean_us']}</td><td>{t['latency_p95_us']}</td><td>{t['latency_worst_us']}</td>"
        f"<td>{t['deadline_us']}</td><td class='{'bad' if t['misses'] else 'ok'}'>{len(t['misses'])}</td></tr>"
        for t in th)
    miss_rows = "".join(f"<tr><td>{html.escape(t['thread'])}</td><td>{m['t_ns']}</td>"
                        f"<td>{m['latency_us']}</td><td>{m['deadline_us']}</td><td>{m['over_us']}</td></tr>"
                        for t in th for m in t["misses"]) or "<tr><td colspan=5>None</td></tr>"
    inv_rows = "".join(f"<tr><td>{html.escape(i['resource'])}</td><td>{html.escape(i['holder'])} (prio {i['holder_priority']})</td>"
                       f"<td>{html.escape(i['waiter'])} (prio {i['waiter_priority']})</td><td>{i['blocked_us']}</td></tr>"
                       for i in inv) or "<tr><td colspan=4>None detected (needs lock_acquire/lock_wait/lock_release events)</td></tr>"
    warn = "<p class='warn'>⚠️ SYNTHETIC sample data — generated for demonstration, NOT captured from QNX hardware/QEMU.</p>" if synthetic else ""
    return f"""<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">
<title>{html.escape(title)}</title><style>
body{{font-family:system-ui,sans-serif;max-width:900px;margin:2rem auto;padding:0 1rem;color:#14202b}}
table{{border-collapse:collapse;width:100%;margin:1rem 0}}th,td{{border:1px solid #ccd;padding:.4rem .6rem;text-align:right}}
th:first-child,td:first-child{{text-align:left}}.bad{{color:#b00020;font-weight:700}}.ok{{color:#137333}}
.warn{{background:#fff4d6;border:1px solid #e0a800;padding:.7rem;border-radius:6px}}
.verdict{{font-size:1.25rem;font-weight:700}}code{{background:#eef;padding:.1rem .3rem;border-radius:3px}}
</style></head><body><h1>🔍 {html.escape(title)}</h1>{warn}
<p class="verdict">{verdict}</p>
<p>{result['events']} events · {len(th)} threads · span {result['span_ms']} ms ·
{result['total_misses']} deadline miss(es) · {len(inv)} suspected inversion(s).
Host-side analysis of QNX 8.0 logs (slog2info / tracelogger exports); QNX priority: higher = more important.</p>
<h2>Per-thread timing (µs)</h2><table><tr><th>Thread</th><th>Prio</th><th>Jobs</th><th>Period</th>
<th>Jitter (max−min)</th><th>Max dev.</th><th>Latency mean</th><th>p95</th><th>Worst</th><th>Deadline</th><th>Misses</th></tr>{rows}</table>
<h2>Period jitter by thread</h2>{_bars([(t['thread'],t['jitter_us'] or 0) for t in th],'µs','#3367d6')}
<h2>Worst-case latency by thread</h2>{_bars([(t['thread'],t['latency_worst_us'] or 0) for t in th],'µs','#b00020')}
<h2>Deadline misses</h2><table><tr><th>Thread</th><th>Release t_ns</th><th>Latency µs</th><th>Deadline µs</th><th>Over µs</th></tr>{miss_rows}</table>
<h2>Suspected priority inversion</h2><p>A higher-priority thread waited on a resource held by a
lower-priority thread. <em>Suspected</em>, not proven harmful: QNX priority inheritance/ceiling
may already bound the block — check your mutex protocol before redesigning.</p>
<table><tr><th>Resource</th><th>Holder</th><th>Waiter</th><th>Blocked µs</th></tr>{inv_rows}</table>
<h2>Method &amp; limits</h2><ul>
<li>Latency = release→finish, paired FIFO per thread. Jitter = max−min inter-release period.</li>
<li>slog2info timestamps are coarse (QNX docs: seconds-level, for sequencing) — prefer
<code>t_ns=</code> markers from <code>ClockCycles()</code>/TraceEvent or tracelogger CSV for µs claims.</li>
<li>Only events present in the log are analyzed; absent lock events ⇒ no inversion detection.</li></ul>
<footer><small>Generated by QNX Deadline Lens (MIT). Host tool for QNX 8.0 software.</small></footer>
</body></html>"""

def main(argv=None):
    ap = argparse.ArgumentParser(description="Analyze QNX 8.0 logs for jitter, deadline misses, priority inversion.")
    ap.add_argument("inputs", nargs="+", help="CSV (tracelogger-like) and/or slog2info-like text logs")
    ap.add_argument("--out", default="report.html"); ap.add_argument("--json", dest="json_out")
    ap.add_argument("--deadline-us", type=float, help="default deadline if log declares none")
    ap.add_argument("--synthetic", action="store_true", help="label report as synthetic sample data")
    ap.add_argument("--fail-on-miss", action="store_true", help="exit 2 if any deadline miss (CI gate)")
    a = ap.parse_args(argv)
    events = []
    for p in a.inputs: events += parse_text(Path(p).read_text(errors="replace"), p)
    if not events:
        print("No recognizable events. See README for the two input formats.", file=sys.stderr); return 1
    result = analyze(events, a.deadline_us)
    Path(a.out).write_text(render_html(result, synthetic=a.synthetic))
    if a.json_out: Path(a.json_out).write_text(json.dumps(result, indent=2))
    print(f"{result['events']} events, {len(result['threads'])} threads, "
          f"{result['total_misses']} miss(es), {len(result['inversions'])} suspected inversion(s) -> {a.out}")
    return 2 if (a.fail_on_miss and result["total_misses"]) else 0

if __name__ == "__main__":
    raise SystemExit(main())

#!/usr/bin/env python3
"""slogscope — host-side health analyser for QNX 8.0 slog2 logs.

QNX developers capture system logs from a target (or QEMU) with `slog2info`
and then eyeball thousands of lines on the host. slogscope turns that dump
into a health report in one command:

  * boot timeline        — when each process first spoke, relative to t0
  * severity profile     — counts per QNX severity level (_SLOG2_SEV*)
  * severity hotspots    — which processes emit the errors/warnings
  * heartbeat gaps       — silences >= N seconds (watchdog/stall suspects)
  * error bursts         — clusters of >= N errors inside a short window
  * process lifecycles   — first/last event and volume per program
  * repeated messages    — the noisiest identical messages

Input format: `slog2info -s` text export, one event per line. On QNX 8.0:

  Dec 11 22:08:07.302              slogscope_probe.4               health      0  4  message text

  fields: date, time (ms), buffer-set.verbosity, buffer name, code,
  severity (the `-s` column), message. Export with `slog2info -s` so the
  severity column is present; without it slogscope falls back to the
  buffer-set verbosity digit, which is NOT the event severity.
  Severity follows QNX: 0 SHUTDOWN, 1 CRITICAL, 2 ERROR, 3 WARNING,
  4 NOTICE, 5 INFO, 6 DEBUG1, 7 DEBUG2.

A pid/tid variant (`... 5  1234  5678  myprog  message`) is also accepted.

Pure Python 3 standard library — no dependencies, runs anywhere a QNX
developer has a host (Linux/macOS/Windows). Targets QNX SDP 8.0 logs.

Usage:
  slogscope.py <logfile> [--html report.html] [--json report.json]
                         [--gap SECONDS] [--burst N] [--burst-window SECONDS]
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from string import Template

# QNX 8.0 slog2info format (with -s severity column):
#   Dec 11 22:08:07.302              slogscope_probe.4               health*     0  4  msg
# The digit after the buffer-set name is its verbosity, NOT severity;
# severity is the -s column after the event code.
REAL_RE = re.compile(
    r"^(?P<mon>[A-Z][a-z]{2}) (?P<day>\d{2}) (?P<time>\d{2}:\d{2}:\d{2}\.\d{3})"
    r"\s+(?P<prog>[\w.\-]+)\.(?P<verb>\d)\s+(?P<buffer>\S+?)\*?\s+(?P<code>-?\d+)"
    r"(?:\s{2}(?P<sev>\d))?\s{2}(?P<msg>.*)$"
)
# pid/tid variant:
#   Dec 05 22:10:01.123  5  1234  5678  myprog  msg
LINE_RE = re.compile(
    r"^(?P<mon>[A-Z][a-z]{2}) (?P<day>\d{2}) (?P<time>\d{2}:\d{2}:\d{2}\.\d{3})"
    r"\s+(?P<sev>\d+)\s+(?P<pid>\d+)\s+(?P<tid>\d+)\s+(?P<prog>\S+)\s+(?P<msg>.*)$"
)

# QNX _SLOG2_SEV* levels (slog2.h)
SEVERITY = {0: "SHUTDOWN", 1: "CRITICAL", 2: "ERROR", 3: "WARNING",
            4: "NOTICE", 5: "INFO", 6: "DEBUG1", 7: "DEBUG2"}
SEV_COLORS = {"SHUTDOWN": "#000000", "CRITICAL": "#c0392b", "ERROR": "#e74c3c",
              "WARNING": "#e67e22", "NOTICE": "#2980b9", "INFO": "#27ae60",
              "DEBUG1": "#95a5a6", "DEBUG2": "#bdc3c7"}
MONTHS = {m: i + 1 for i, m in enumerate(
    ["Jan", "Feb", "Mar", "Apr", "May", "Jun",
     "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"])}


@dataclass
class Event:
    ts: datetime
    sev: int
    pid: int
    tid: int
    prog: str
    msg: str

    @property
    def severity_name(self) -> str:
        return SEVERITY.get(self.sev, f"SEV{self.sev}")


@dataclass
class Analysis:
    source: str = ""
    events: list = field(default_factory=list)
    unparsed: int = 0
    gaps: list = field(default_factory=list)       # (seconds, before, after)
    bursts: list = field(default_factory=list)     # (start, end, count)
    hotspots: Counter = field(default_factory=Counter)
    procs: dict = field(default_factory=dict)      # prog -> [first, last, n]
    messages: Counter = field(default_factory=Counter)

    @property
    def start(self):
        return self.events[0].ts if self.events else None

    @property
    def end(self):
        return self.events[-1].ts if self.events else None

    @property
    def duration_s(self) -> float:
        return (self.end - self.start).total_seconds() if self.events else 0.0

    @property
    def sev_counts(self) -> dict:
        out: dict[str, int] = {}
        for e in self.events:
            out[e.severity_name] = out.get(e.severity_name, 0) + 1
        return out

    def boot_timeline(self) -> list:
        """(offset_seconds, prog) of each program's first event, sorted."""
        if not self.events:
            return []
        t0 = self.start
        return sorted(((f - t0).total_seconds(), p)
                      for p, (f, _l, _n) in self.procs.items())


def parse_line(line: str, year: int = 2026) -> Event | None:
    line = line.strip()
    m = REAL_RE.match(line)
    if m:
        g = m.groupdict()
        hh, mm, ss = g["time"].split(":")
        sec, ms = ss.split(".")
        ts = datetime(year, MONTHS[g["mon"]], int(g["day"]),
                      int(hh), int(mm), int(sec), int(ms) * 1000)
        sev = int(g["sev"]) if g["sev"] is not None else int(g["verb"])
        return Event(ts=ts, sev=sev, pid=0, tid=0,
                     prog=g["prog"], msg=g["msg"])
    m = LINE_RE.match(line)
    if not m:
        return None
    g = m.groupdict()
    hh, mm, ss = g["time"].split(":")
    sec, ms = ss.split(".")
    ts = datetime(year, MONTHS[g["mon"]], int(g["day"]),
                  int(hh), int(mm), int(sec), int(ms) * 1000)
    return Event(ts=ts, sev=int(g["sev"]), pid=int(g["pid"]),
                 tid=int(g["tid"]), prog=g["prog"], msg=g["msg"])


def analyse(path: Path, gap_threshold_s: float = 5.0,
            burst_n: int = 5, burst_window_s: float = 10.0) -> Analysis:
    a = Analysis(source=path.name)
    prev: Event | None = None
    errors: list[Event] = []
    for raw in path.read_text(errors="replace").splitlines():
        if raw.lstrip().startswith("#"):
            continue  # labelled-sample comment line, not a log event
        ev = parse_line(raw)
        if ev is None:
            if raw.strip():
                a.unparsed += 1
            continue
        a.events.append(ev)
        if ev.sev <= 3:
            a.hotspots[ev.prog] += 1
        if ev.sev <= 2:
            errors.append(ev)
        a.messages[(ev.prog, ev.msg)] += 1
        rec = a.procs.setdefault(ev.prog, [ev.ts, ev.ts, 0])
        rec[1] = ev.ts
        rec[2] += 1
        if prev is not None:
            gap = (ev.ts - prev.ts).total_seconds()
            if gap >= gap_threshold_s:
                a.gaps.append((gap, prev, ev))
        prev = ev
    # error bursts: sliding window over error events
    i = 0
    while i < len(errors):
        j = i
        while (j + 1 < len(errors)
               and (errors[j + 1].ts - errors[i].ts).total_seconds()
               <= burst_window_s):
            j += 1
        if j - i + 1 >= burst_n:
            a.bursts.append((errors[i].ts, errors[j].ts, j - i + 1))
            i = j + 1
        else:
            i += 1
    return a


def verdict(a: Analysis) -> str:
    sev = a.sev_counts
    if sev.get("SHUTDOWN") or sev.get("CRITICAL", 0) >= 3:
        return "UNHEALTHY — critical/shutdown events present"
    if a.bursts or sev.get("ERROR", 0) >= 5:
        return "DEGRADED — error bursts or repeated errors"
    if a.gaps or sev.get("WARNING", 0) >= 5:
        return "WATCH — heartbeat gaps or repeated warnings"
    return "HEALTHY — no criticals, bursts, or long silences"


def terminal_summary(a: Analysis) -> str:
    sev = a.sev_counts
    lines = [
        f"slogscope — {a.source}",
        f"verdict: {verdict(a)}",
        f"events: {len(a.events)}  unparsed: {a.unparsed}  "
        f"window: {a.duration_s:.1f}s ({a.start} .. {a.end})",
        "severity: " + ", ".join(
            f"{k}={sev[k]}" for k in SEVERITY.values() if k in sev),
        f"processes: {len(a.procs)}  hotspots(sev<=3): "
        + (", ".join(f"{p}={c}" for p, c in a.hotspots.most_common(5))
           or "none"),
        f"gaps: {len(a.gaps)}"
        + (f"  longest {max(g[0] for g in a.gaps):.1f}s after "
           f"{max(a.gaps, key=lambda g: g[0])[1].prog}" if a.gaps else ""),
        f"error bursts: {len(a.bursts)}"
        + (f"  worst {max(b[2] for b in a.bursts)} errors in "
           f"{(max(a.bursts, key=lambda b: b[2])[1] - max(a.bursts, key=lambda b: b[2])[0]).total_seconds():.1f}s"
           if a.bursts else ""),
        "boot timeline: " + ", ".join(
            f"{p} +{o:.2f}s" for o, p in a.boot_timeline()[:8]),
    ]
    return "\n".join(lines)


def _svg_bars(counts: dict) -> str:
    """Inline SVG severity histogram, no JS, no external assets."""
    items = [(k, counts.get(k, 0)) for k in SEVERITY.values()]
    peak = max((c for _k, c in items), default=0) or 1
    w, h, bw, pad = 720, 180, 78, 24
    parts = [f'<svg width="{w}" height="{h + pad + 34}" '
             f'xmlns="http://www.w3.org/2000/svg" role="img">']
    for i, (name, c) in enumerate(items):
        bh = int(h * c / peak)
        x = 16 + i * (bw + 8)
        parts.append(
            f'<rect x="{x}" y="{pad + h - bh}" width="{bw}" height="{bh}" '
            f'fill="{SEV_COLORS[name]}" rx="3"/>'
            f'<text x="{x + bw // 2}" y="{pad + h - bh - 6}" text-anchor="middle" '
            f'font-size="13" font-weight="bold">{c}</text>'
            f'<text x="{x + bw // 2}" y="{pad + h + 18}" text-anchor="middle" '
            f'font-size="11">{name}</text>')
    parts.append("</svg>")
    return "".join(parts)


HTML_TMPL = Template("""<!doctype html><html lang="en"><head><meta charset="utf-8">
<title>slogscope — QNX slog2 health report: $source</title>
<style>
body{font-family:system-ui,-apple-system,sans-serif;max-width:920px;
margin:2em auto;padding:0 1em;color:#1a1a2e;background:#fafafa}
h1{font-size:1.5em;margin-bottom:.1em}h2{margin-top:1.4em;font-size:1.1em}
.sub{color:#555}.verdict{font-size:1.15em;font-weight:700;padding:.6em .9em;
border-radius:8px;background:#eaf7ee;border:1px solid #27ae60}
.verdict.bad{background:#fdecea;border-color:#c0392b}
.verdict.warn{background:#fef5e7;border-color:#e67e22}
table{border-collapse:collapse;width:100%;background:#fff}
td,th{border:1px solid #ddd;padding:.35em .6em;text-align:left;font-size:.93em}
th{background:#eef}.err{color:#b00;font-weight:700}
.cards{display:flex;gap:12px;flex-wrap:wrap;margin:1em 0}
.card{background:#fff;border:1px solid #ddd;border-radius:8px;
padding:.7em 1em;min-width:130px}.card b{font-size:1.3em;display:block}
</style></head><body>
<h1>slogscope — QNX slog2 health report</h1>
<p class="sub">Source: <b>$source</b> · QNX SDP 8.0 slog2 export ·
generated by slogscope (host tool)</p>
<p class="verdict $vclass">$verdict</p>
<div class="cards">
<div class="card"><b>$n</b>events</div>
<div class="card"><b>$dur s</b>window</div>
<div class="card"><b>$nproc</b>processes</div>
<div class="card"><b>$ngaps</b>heartbeat gaps</div>
<div class="card"><b>$nbursts</b>error bursts</div>
</div>
<p class="sub">$start → $end · unparsed lines: $unparsed</p>
<h2>Severity profile (QNX _SLOG2_SEV*)</h2>
$svg
<h2>Boot timeline (first event per process)</h2>
<table><tr><th>Offset</th><th>Process</th></tr>$boot_rows</table>
<h2>Severity hotspots (sev ≤ 3)</h2>
<table><tr><th>Process</th><th>Warnings+errors</th></tr>$hot_rows</table>
<h2>Heartbeat gaps</h2>
<table><tr><th>Gap</th><th>Last event before</th><th>First event after</th></tr>
$gap_rows</table>
<h2>Error bursts</h2>
<table><tr><th>Errors</th><th>From</th><th>To</th></tr>$burst_rows</table>
<h2>Process lifecycles</h2>
<table><tr><th>Program</th><th>Events</th><th>First</th><th>Last</th></tr>
$proc_rows</table>
<h2>Noisiest repeated messages</h2>
<table><tr><th>Count</th><th>Program</th><th>Message</th></tr>$msg_rows</table>
<p class="sub"><small>slogscope — Developer Tooling &amp; Host Tools,
QNX Global Hackathon 2026. Sample logs in the repo are labelled synthetic;
point slogscope at a real slog2info export from your QNX 8.0 target.</small></p>
</body></html>""")


def html_report(a: Analysis) -> str:
    v = verdict(a)
    vclass = ("bad" if v.startswith(("UNHEALTHY", "DEGRADED"))
              else "warn" if v.startswith("WATCH") else "")
    boot_rows = "".join(
        f"<tr><td>+{o:.2f}s</td><td>{p}</td></tr>"
        for o, p in a.boot_timeline())
    hot_rows = "".join(
        f'<tr><td>{p}</td><td class="err">{c}</td></tr>'
        for p, c in a.hotspots.most_common()) or \
        "<tr><td colspan=2>none</td></tr>"
    def tstr(ts):
        return ts.strftime("%H:%M:%S") + f".{ts.microsecond // 1000:03d}"
    gap_rows = "".join(
        f"<tr><td>{g:.1f}s</td><td>{b.prog} @ {tstr(b.ts)} — {b.msg}</td>"
        f"<td>{af.prog} @ {tstr(af.ts)} — {af.msg}</td></tr>"
        for g, b, af in sorted(a.gaps, key=lambda x: -x[0])[:10]) or \
        "<tr><td colspan=3>none</td></tr>"
    burst_rows = "".join(
        f'<tr><td class="err">{c}</td><td>{s}</td><td>{e}</td></tr>'
        for s, e, c in a.bursts) or "<tr><td colspan=3>none</td></tr>"
    def tstr(ts):
        return ts.strftime("%H:%M:%S") + f".{ts.microsecond // 1000:03d}"
    proc_rows = "".join(
        f"<tr><td>{p}</td><td>{n}</td><td>{tstr(f)}</td><td>{tstr(l)}</td></tr>"
        for p, (f, l, n) in sorted(a.procs.items()))
    msg_rows = "".join(
        f"<tr><td>{c}</td><td>{p}</td><td>{m}</td></tr>"
        for (p, m), c in a.messages.most_common(8) if c > 1) or \
        "<tr><td colspan=3>none repeated</td></tr>"
    return HTML_TMPL.substitute(
        source=a.source, verdict=v, vclass=vclass, n=len(a.events),
        dur=f"{a.duration_s:.1f}", nproc=len(a.procs), ngaps=len(a.gaps),
        nbursts=len(a.bursts), start=a.start, end=a.end,
        unparsed=a.unparsed, svg=_svg_bars(a.sev_counts),
        boot_rows=boot_rows, hot_rows=hot_rows, gap_rows=gap_rows,
        burst_rows=burst_rows, proc_rows=proc_rows, msg_rows=msg_rows)


def json_report(a: Analysis) -> dict:
    return {
        "source": a.source,
        "verdict": verdict(a),
        "events": len(a.events),
        "unparsed": a.unparsed,
        "window_seconds": round(a.duration_s, 3),
        "start": a.start.isoformat() if a.start else None,
        "end": a.end.isoformat() if a.end else None,
        "severity": a.sev_counts,
        "hotspots": dict(a.hotspots.most_common()),
        "gaps": [{"seconds": round(g, 3), "after": b.prog,
                  "before_next": af.prog} for g, b, af in a.gaps],
        "bursts": [{"errors": c, "from": s.isoformat(), "to": e.isoformat()}
                   for s, e, c in a.bursts],
        "boot_timeline": [{"offset_s": round(o, 3), "process": p}
                          for o, p in a.boot_timeline()],
        "processes": {p: {"events": n, "first": f.isoformat(),
                          "last": l.isoformat()}
                      for p, (f, l, n) in sorted(a.procs.items())},
    }


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(
        description="Host-side health analyser for QNX 8.0 slog2 logs.")
    ap.add_argument("logfile", help="slog2info text export to analyse")
    ap.add_argument("--html", metavar="OUT", help="write HTML report")
    ap.add_argument("--json", metavar="OUT", help="write JSON report")
    ap.add_argument("--gap", type=float, default=5.0,
                    help="heartbeat-gap threshold in seconds (default 5)")
    ap.add_argument("--burst", type=int, default=5,
                    help="errors needed to call it a burst (default 5)")
    ap.add_argument("--burst-window", type=float, default=10.0,
                    help="burst window in seconds (default 10)")
    args = ap.parse_args(argv[1:])
    path = Path(args.logfile)
    if not path.is_file():
        print(f"slogscope: no such file: {path}", file=sys.stderr)
        return 2
    a = analyse(path, gap_threshold_s=args.gap, burst_n=args.burst,
                burst_window_s=args.burst_window)
    print(terminal_summary(a))
    if args.html:
        Path(args.html).write_text(html_report(a))
        print(f"html report: {args.html}")
    if args.json:
        Path(args.json).write_text(json.dumps(json_report(a), indent=2))
        print(f"json report: {args.json}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))

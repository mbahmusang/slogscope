#!/usr/bin/env python3
"""Tests for slogscope — run: python3 test_slogscope.py (no deps)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from slogscope import analyse, html_report, json_report, parse_line, verdict

SAMPLES = Path(__file__).parent / "samples"
failures = []


def check(name, cond, detail=""):
    print(("PASS " if cond else "FAIL ") + name + (f" — {detail}" if detail and not cond else ""))
    if not cond:
        failures.append(name)


# parser
ev = parse_line("Dec 05 22:10:01.123  5  1234  5678  myprog  hello world")
check("parse fields", ev and ev.sev == 5 and ev.pid == 1234
      and ev.tid == 5678 and ev.prog == "myprog" and ev.msg == "hello world")
check("parse rejects junk", parse_line("not a log line") is None)
check("severity name", ev.severity_name == "INFO")

# boot sample
a = analyse(SAMPLES / "sample-boot.slog")
check("boot events", len(a.events) == 14, str(len(a.events)))
check("boot unparsed", a.unparsed == 0)
check("boot severity", a.sev_counts.get("CRITICAL") == 1
      and a.sev_counts.get("ERROR") == 1
      and a.sev_counts.get("WARNING") == 2)
check("boot gap", len(a.gaps) == 1 and abs(a.gaps[0][0] - 5.5) < 0.01)
check("boot hotspot", a.hotspots.most_common(1)[0] == ("io_net", 2))
check("boot timeline first", a.boot_timeline()[0][1] == "slog2info")

# watchdog stall sample
b = analyse(SAMPLES / "sample-watchdog-stall.slog")
check("stall gap 14s", any(abs(g - 14.0) < 0.01 for g, _x, _y in b.gaps),
      str([g for g, _x, _y in b.gaps]))
check("stall verdict", verdict(b).startswith("WATCH"), verdict(b))

# error storm sample
c = analyse(SAMPLES / "sample-error-storm.slog")
check("storm burst", len(c.bursts) >= 1 and c.bursts[0][2] >= 9,
      str(c.bursts))
check("storm verdict", verdict(c).startswith(("DEGRADED", "UNHEALTHY")),
      verdict(c))
check("storm hotspot", c.hotspots.most_common(1)[0][0] == "i2c_master")

# real QNX 8.0 QEMU capture (slog2info -s)
ev = parse_line("Dec 11 22:09:31.828              slogscope_probe.4"
                "               health      0  1  watchdog: heartbeat lost")
check("parse real slog2info -s", ev is not None and ev.sev == 1
      and ev.prog == "slogscope_probe", str(ev))
q = analyse(SAMPLES / "qemu-capture.slog")
check("capture events", len(q.events) == 19 and q.unparsed == 0,
      f"{len(q.events)} events, {q.unparsed} unparsed")
check("capture severity", q.sev_counts.get("CRITICAL") == 1
      and q.sev_counts.get("ERROR") == 6, str(q.sev_counts))
check("capture gap+burst", len(q.gaps) == 1 and len(q.bursts) == 1,
      f"gaps={q.gaps} bursts={q.bursts}")

# reports render
html = html_report(c)
check("html has verdict + svg", "slogscope" in html and "<svg" in html)
js = json_report(c)
check("json shape", js["events"] == len(c.events) and "severity" in js)

print(f"\n{len(failures)} failure(s)")
raise SystemExit(1 if failures else 0)

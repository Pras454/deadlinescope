#!/usr/bin/env python3
"""DeadlineScope: analyze QNX 8.0 scheduling traces for real-time faults.

DeadlineScope is a Linux host tool for QNX 8.0 developers. It reads a
structured trace captured from a QNX target (the bundled demo app emits
this format, and QNX traceprinter output can be converted to it) and
reports two classic real-time faults:

1. Deadline misses - a periodic job that completes after its period.
2. Priority inversion - a high-priority thread blocked on a mutex held
   by a low-priority thread while a mid-priority thread runs.

Trace format (CSV, one event per line):
    time_ns,thread,priority,event,detail
    1000000,ctrl,40,release,period_ns=5000000
    2400000,ctrl,40,complete,
    3000000,logger,10,lock_acquire,resource=bus
    3100000,ctrl,40,lock_block,resource=bus
    3200000,telemetry,20,run,
    3900000,logger,10,lock_release,resource=bus
    3950000,ctrl,40,lock_acquire,resource=bus

Usage:
    python3 deadlinescope.py trace.csv [--json report.json] [--html report.html]
"""

import argparse
import csv
import json
import sys
from dataclasses import dataclass, field


@dataclass
class Event:
    time_ns: int
    thread: str
    priority: int
    event: str
    detail: dict


@dataclass
class Finding:
    kind: str
    thread: str
    start_ns: int
    end_ns: int
    description: str
    evidence: list = field(default_factory=list)


def parse_detail(raw):
    detail = {}
    for part in (raw or "").split(";"):
        part = part.strip()
        if not part:
            continue
        if "=" in part:
            key, value = part.split("=", 1)
            detail[key.strip()] = value.strip()
        else:
            detail[part] = ""
    return detail


def load_trace(path):
    events = []
    with open(path, newline="") as handle:
        reader = csv.DictReader(handle)
        required = {"time_ns", "thread", "priority", "event"}
        if reader.fieldnames is None or not required.issubset(set(reader.fieldnames)):
            raise ValueError(
                "trace must have header: time_ns,thread,priority,event,detail"
            )
        for row in reader:
            events.append(
                Event(
                    time_ns=int(row["time_ns"]),
                    thread=row["thread"].strip(),
                    priority=int(row["priority"]),
                    event=row["event"].strip(),
                    detail=parse_detail(row.get("detail", "")),
                )
            )
    events.sort(key=lambda e: e.time_ns)
    return events


def detect_deadline_misses(events):
    findings = []
    pending = {}  # thread -> (release_time, period_ns)
    for ev in events:
        if ev.event == "release":
            period = ev.detail.get("period_ns")
            pending[ev.thread] = (ev.time_ns, int(period) if period else None)
        elif ev.event == "complete" and ev.thread in pending:
            release_time, period = pending.pop(ev.thread)
            if period is None:
                continue
            duration = ev.time_ns - release_time
            if duration > period:
                findings.append(
                    Finding(
                        kind="deadline_miss",
                        thread=ev.thread,
                        start_ns=release_time,
                        end_ns=ev.time_ns,
                        description=(
                            f"Thread '{ev.thread}' (priority {ev.priority}) took "
                            f"{duration / 1e6:.3f} ms for a job with period "
                            f"{period / 1e6:.3f} ms; missed by "
                            f"{(duration - period) / 1e6:.3f} ms."
                        ),
                        evidence=[
                            f"release at {release_time} ns",
                            f"complete at {ev.time_ns} ns",
                        ],
                    )
                )
    return findings


def detect_priority_inversion(events):
    findings = []
    holders = {}  # resource -> (thread, priority, acquire_time)
    blocked = {}  # (thread, resource) -> (block_time, priority)
    for ev in events:
        resource = ev.detail.get("resource", "")
        if ev.event == "lock_acquire" and resource:
            holders[resource] = (ev.thread, ev.priority, ev.time_ns)
            blocked.pop((ev.thread, resource), None)
        elif ev.event == "lock_block" and resource:
            blocked[(ev.thread, resource)] = (ev.time_ns, ev.priority)
        elif ev.event == "lock_release" and resource:
            holders.pop(resource, None)
        elif ev.event == "run":
            for (waiter, res), (block_time, waiter_prio) in list(blocked.items()):
                holder = holders.get(res)
                if holder is None:
                    continue
                holder_thread, holder_prio, _ = holder
                if holder_prio < ev.priority < waiter_prio:
                    findings.append(
                        Finding(
                            kind="priority_inversion",
                            thread=waiter,
                            start_ns=block_time,
                            end_ns=ev.time_ns,
                            description=(
                                f"Thread '{waiter}' (priority {waiter_prio}) is "
                                f"blocked on '{res}' held by '{holder_thread}' "
                                f"(priority {holder_prio}) while "
                                f"'{ev.thread}' (priority {ev.priority}) runs."
                            ),
                            evidence=[
                                f"'{waiter}' blocked at {block_time} ns",
                                f"'{ev.thread}' ran at {ev.time_ns} ns",
                            ],
                        )
                    )
                    blocked.pop((waiter, res), None)
    return findings


def thread_stats(events):
    """Per-thread job response-time statistics from release/complete pairs."""
    stats = {}
    pending = {}
    for ev in events:
        info = stats.setdefault(
            ev.thread,
            {
                "priority": ev.priority,
                "events": 0,
                "jobs": 0,
                "misses": 0,
                "worst_response_ms": 0.0,
                "avg_response_ms": 0.0,
                "_response_total_ns": 0,
            },
        )
        info["events"] += 1
        if ev.event == "release":
            period = ev.detail.get("period_ns")
            pending[ev.thread] = (ev.time_ns, int(period) if period else None)
        elif ev.event == "complete" and ev.thread in pending:
            release_time, period = pending.pop(ev.thread)
            response_ns = ev.time_ns - release_time
            info["jobs"] += 1
            info["_response_total_ns"] += response_ns
            info["worst_response_ms"] = max(
                info["worst_response_ms"], round(response_ns / 1e6, 3)
            )
            if period is not None and response_ns > period:
                info["misses"] += 1
    for info in stats.values():
        if info["jobs"]:
            info["avg_response_ms"] = round(
                info["_response_total_ns"] / info["jobs"] / 1e6, 3
            )
        del info["_response_total_ns"]
    return stats


def summarize(events, findings):
    threads = thread_stats(events)
    duration_ns = (events[-1].time_ns - events[0].time_ns) if events else 0
    return {
        "events": len(events),
        "duration_ms": round(duration_ns / 1e6, 3),
        "threads": threads,
        "findings": [
            {
                "kind": f.kind,
                "thread": f.thread,
                "start_ns": f.start_ns,
                "end_ns": f.end_ns,
                "description": f.description,
                "evidence": f.evidence,
            }
            for f in findings
        ],
        "verdict": "FAULTS FOUND" if findings else "CLEAN",
    }


def render_text(report):
    lines = [
        "DeadlineScope report",
        f"Events analyzed: {report['events']} over {report['duration_ms']} ms",
        f"Verdict: {report['verdict']}",
        "",
    ]
    if not report["findings"]:
        lines.append("No deadline misses or priority inversions detected.")
    lines.append("Thread statistics:")
    for name in sorted(report["threads"]):
        info = report["threads"][name]
        lines.append(
            f"  {name} (priority {info['priority']}): {info['jobs']} jobs, "
            f"{info['misses']} misses, worst response "
            f"{info['worst_response_ms']} ms, avg response "
            f"{info['avg_response_ms']} ms"
        )
    lines.append("")
    for f in report["findings"]:
        lines.append(f"[{f['kind']}] {f['description']}")
        for item in f["evidence"]:
            lines.append(f"    - {item}")
    return "\n".join(lines)


def render_html(report):
    rows = "".join(
        f"<tr><td>{f['kind']}</td><td>{f['thread']}</td>"
        f"<td>{f['description']}</td></tr>"
        for f in report["findings"]
    ) or '<tr><td colspan="3">No faults detected.</td></tr>'
    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<title>DeadlineScope report</title></head><body>
<h1>DeadlineScope report</h1>
<p>Events analyzed: {report['events']} over {report['duration_ms']} ms.
Verdict: <strong>{report['verdict']}</strong></p>
<table border="1" cellspacing="0" cellpadding="6">
<tr><th>Fault</th><th>Thread</th><th>Description</th></tr>
{rows}
</table>
</body></html>
"""


def main(argv=None):
    parser = argparse.ArgumentParser(description="Analyze a QNX scheduling trace.")
    parser.add_argument("trace", help="CSV trace file")
    parser.add_argument("--json", help="also write a JSON report to this path")
    parser.add_argument("--html", help="also write an HTML report to this path")
    args = parser.parse_args(argv)

    events = load_trace(args.trace)
    findings = detect_deadline_misses(events) + detect_priority_inversion(events)
    findings.sort(key=lambda f: f.start_ns)
    report = summarize(events, findings)

    print(render_text(report))
    if args.json:
        with open(args.json, "w") as handle:
            json.dump(report, handle, indent=2)
    if args.html:
        with open(args.html, "w") as handle:
            handle.write(render_html(report))
    return 1 if findings else 0


if __name__ == "__main__":
    sys.exit(main())

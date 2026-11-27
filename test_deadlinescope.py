import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from deadlinescope import (
    detect_deadline_misses,
    detect_priority_inversion,
    load_trace,
    summarize,
)

SAMPLE = """time_ns,thread,priority,event,detail
1000000,ctrl,40,release,period_ns=5000000
1500000,logger,10,lock_acquire,resource=bus
2000000,ctrl,40,lock_block,resource=bus
2500000,telemetry,20,run,
8000000,logger,10,lock_release,resource=bus
8100000,ctrl,40,lock_acquire,resource=bus
9000000,ctrl,40,complete,
10000000,ctrl,40,release,period_ns=5000000
11000000,ctrl,40,complete,
"""

CLEAN = """time_ns,thread,priority,event,detail
1000000,ctrl,40,release,period_ns=5000000
2000000,ctrl,40,complete,
"""


def write(tmp_path, text):
    path = tmp_path / "trace.csv"
    path.write_text(text)
    return str(path)


def test_deadline_miss_detected(tmp_path):
    events = load_trace(write(tmp_path, SAMPLE))
    misses = detect_deadline_misses(events)
    assert len(misses) == 1
    assert misses[0].thread == "ctrl"
    assert "missed by 3.000 ms" in misses[0].description


def test_priority_inversion_detected(tmp_path):
    events = load_trace(write(tmp_path, SAMPLE))
    inversions = detect_priority_inversion(events)
    assert len(inversions) == 1
    assert inversions[0].thread == "ctrl"
    assert "telemetry" in inversions[0].description


def test_clean_trace_has_no_findings(tmp_path):
    events = load_trace(write(tmp_path, CLEAN))
    findings = detect_deadline_misses(events) + detect_priority_inversion(events)
    report = summarize(events, findings)
    assert report["verdict"] == "CLEAN"
    assert report["threads"]["ctrl"]["jobs"] == 1


def test_thread_stats_report_worst_response_and_misses(tmp_path):
    events = load_trace(write(tmp_path, SAMPLE))
    report = summarize(events, [])
    ctrl = report["threads"]["ctrl"]
    assert ctrl["jobs"] == 2
    assert ctrl["misses"] == 1
    assert ctrl["worst_response_ms"] == 8.0
    assert ctrl["avg_response_ms"] == 4.5


def test_malformed_trace_rejected(tmp_path):
    path = tmp_path / "bad.csv"
    path.write_text("time,thread\n1,ctrl\n")
    try:
        load_trace(str(path))
    except ValueError:
        return
    raise AssertionError("malformed trace was accepted")

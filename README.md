# DeadlineScope

DeadlineScope is a Linux host tool for QNX 8.0 developers. It analyzes a
scheduling trace captured from a QNX target and reports two classic
real-time faults with evidence:

- **Deadline misses** - a periodic job that completes after its period.
- **Priority inversion** - a high-priority thread blocked on a mutex held
  by a low-priority thread while a mid-priority thread runs.

## Quick start (host tool)

```bash
python3 deadlinescope.py samples/faulty_trace.csv --json report.json --html report.html
python3 deadlinescope.py samples/clean_trace.csv
```

The tool prints a text report, optionally writes JSON and HTML reports,
and exits non-zero when faults are found, so it can gate a CI pipeline.

## QNX 8.0 target demo

`target/qnx_demo.c` runs three `SCHED_FIFO` threads on QNX 8.0
(`ctrl` priority 40, `telemetry` priority 20, `logger` priority 10) and
emits the trace format DeadlineScope reads. The logger holds the `bus`
mutex long enough to create a real priority inversion and a deadline
miss, so the analysis has a genuine fault to find.

Build for QNX 8.0 with the QNX SDP 8.0 toolchain:

```bash
cd target
make qnx        # qcc -Vgcc_ntox86_64
```

Run the binary on a QNX 8.0 target (QEMU x86_64 guest or hardware),
capture stdout to `trace.csv`, then analyze it on the host.

## Trace format

```csv
time_ns,thread,priority,event,detail
1000000,ctrl,40,release,period_ns=5000000
2000000,ctrl,40,lock_block,resource=bus
2500000,telemetry,20,run,
9000000,ctrl,40,complete,
```

Events: `release` (with `period_ns`), `complete`, `run`,
`lock_acquire`, `lock_block`, `lock_release` (with `resource`).

## Tests

```bash
python3 -m pytest tests/
```

## QNX connection

- Target demo is C built with `qcc` from QNX SDP 8.0 for QNX 8.0
  (`-Vgcc_ntox86_64`), using QNX `SCHED_FIFO` scheduling and pthread
  mutexes, and runs on QNX 8.0 under QEMU.
- The host tool analyzes QNX target scheduling behavior: deadline and
  priority-inversion faults that only appear under QNX real-time
  scheduling.

## License

MIT

# 🔍 QNX Deadline Lens

**A host-side tool that turns QNX 8.0 logs into a deadline verdict.**
Feed it a tracelogger/System-Profiler-style CSV export or slog2info-like text
with timing markers, and it reports — per thread — period **jitter**,
**worst-case latency**, **deadline misses**, and **suspected priority
inversion**, as a single self-contained HTML report (inline SVG, no JS,
no dependencies, works offline / in CI artifacts).

Built for the [QNX Global Hackathon](https://qnx.devpost.com/) —
category **Developer Tooling & Host Tools**, plus a step-by-step
[CODELAB.md](CODELAB.md) (Best Codelab/Tutorial entry).

## Why

QNX gives you excellent capture tools (`tracelogger`, System Profiler,
`slog2info`) — but answering *"did any thread miss its deadline, by how
much, and was a low-priority thread holding the lock?"* still means
eyeballing timelines. Deadline Lens is the missing 30-second check:
one command, one HTML file you can attach to a bug report or gate CI on
(`--fail-on-miss` → exit 2).

## Honesty box (read this)

- This is a **host tool** (Windows/macOS/Linux, Python 3.10+, stdlib only)
  that analyzes logs from QNX software. It does **not** run on QNX, and
  was **not** run on QNX hardware or QEMU for this submission.
- Bundled samples in `samples/` are **SYNTHETIC** (seeded generator,
  `generate_samples.py`) imitating QNX log shapes — clearly labelled in
  the files and in the generated report. They demonstrate the analysis,
  not a real target.
- QNX connection: the tool targets QNX SDP 8.0 workflows — `tracelogger`
  kernel traces, System Profiler CSV export, and `slog2info` system logs —
  and models QNX semantics (priority 1–255, higher = more important;
  priority inheritance caveat on inversion findings).

## Quick start (60 seconds, no QNX needed)

```bash
git clone https://github.com/wzdmn/qnx-deadline-lens.git
cd qnx-deadline-lens
python3 generate_samples.py            # synthetic samples (seed 42)
python3 qnx_deadline_lens.py samples/synthetic_trace.csv --synthetic \
    --out examples/report.html --json examples/report.json
# open examples/report.html  -> 1 deadline miss, 1 suspected inversion
python3 -m unittest discover -s tests -v   # 14 tests
```

## Input formats

**1. CSV (tracelogger-like / spreadsheet-friendly)**

```csv
timestamp_ns,thread,priority,event,resource,period_us,deadline_us
0,sensor_ctrl,40,release,,10000,8000
1800000,sensor_ctrl,40,finish,,10000,8000
```

`timestamp_us/ms/s` columns also accepted. Events: `release, start, finish,
lock_acquire, lock_wait, lock_release` (aliases: wakeup/begin/done/unlock…).

**2. slog2info-like text** — any line carrying `key=value` markers:

```
Dec 12 08:00:01.010000 sensor_ctrl[101:1] prio=40 event=release period_us=10000 deadline_us=8000
... t_ns=123456789 thread=control_loop prio=30 event=lock_wait resource=bus_mutex
```

Prefer `t_ns=` markers: QNX's own docs note `slogf()/slog2info` timing is
seconds-level and mainly for sequencing, so µs claims need exact markers
or kernel trace data (see below).

## Capturing real logs on QNX 8.0 (QEMU or Raspberry Pi 5)

> Commands below are taken from QNX SDP 8.0 documentation (URLs cited);
> check `use <utility>` on your target for your exact build. This project
> did not execute them on a target — see Honesty box.

**Kernel trace with tracelogger** (must be root; instrumented `procnto`,
which QNX ships): wide mode, named file, stop after 12 buffers —

```sh
tracelogger -f /dev/shmem/my_tracebuffer.kev -n 12 -w
```
Docs: <https://www.qnx.com/developers/docs/8.0/com.qnx.doc.neutrino.utilities/topic/t/tracelogger.html>
and <https://www.qnx.com/developers/docs/8.0/com.qnx.doc.sat/topic/datacapture_Running_tracelogger.html>

**Inspect the .kev** with traceprinter (runs on QNX OS, Linux, Windows):

```sh
traceprinter -f /dev/shmem/my_tracebuffer.kev -o trace.txt
```
Docs: <https://www.qnx.com/developers/docs/8.0/com.qnx.doc.neutrino.utilities/topic/t/traceprinter.html>

**Or export CSV from the System Profiler** (right-click a dashboard view →
*Export trace data to csv*; Event Table columns include `TimeNs, Cpu,
ClassName, CodeName, OwnerFullName`):
<https://www.qnx.com/developers/docs/8.0/com.qnx.doc.qnxtoolkit.user_guide/topic/using_the_system_profiler.html>
Map those columns to the CSV format above (rename `TimeNs`→`timestamp_ns`,
`OwnerFullName`→`thread`, and label your release/finish/lock events).

**System log** on target:

```sh
slog2info > slog.txt
```
(`slog2info` usage in QNX 8.0 docs:
<https://www.qnx.com/developers/docs/8.0/com.qnx.doc.screen.wfdcfg/topic/manual/cwfdcfg_configure.html>;
timing-accuracy caveat:
<https://www.qnx.com/developers/docs/8.0/com.qnx.doc.neutrino.fastboot/topic/fb_measuring_bootup_time.html>)

**Instrumenting your app** (illustrative — verify against your SDP 8.0
headers): emit markers at job boundaries and around shared mutexes, e.g.
log `t_ns=<ClockCycles-derived ns> thread=<name> prio=<p> event=release
period_us=<P> deadline_us=<D>`, plus `lock_acquire/lock_wait/lock_release
resource=<name>`. Deadline Lens does the rest on the host.

## What it computes

| Metric | Definition |
|---|---|
| Period jitter | max − min inter-release period, plus max deviation from nominal |
| Latency | release → finish, FIFO-paired per thread; mean / p95 / worst |
| Deadline miss | latency > declared (or `--deadline-us`) deadline; lists overage |
| Suspected inversion | higher-priority thread `lock_wait` while lower-priority thread holds the resource; blocked µs. *Suspected*: QNX priority inheritance/ceiling may already bound it |

## Build / run instructions (hackathon requirement)

- **QNX version targeted:** QNX SDP 8.0 (QNX Everywhere, non-commercial).
- **Target:** host tool — any Windows/macOS/Linux host; analyzes logs from
  QNX 8.0 targets incl. QEMU and Raspberry Pi 5. No QNX toolchain needed
  to build/run the tool itself (Python 3.10+ stdlib only, zero installs).
- **Run:** commands in Quick start above. **Test:** `python3 -m unittest discover -s tests -v`.

## Roadmap

Native `.kev` parsing via `traceparser`, live `qconn` streaming, and
per-CPU migration analysis — in that order, driven by user logs.

## AI-use disclosure

This project was built with AI assistance (Muse) during the hackathon
submission period: code, tests, synthetic sample generator, codelab and
docs were AI-drafted and then executed/verified (unit tests + generated
example report) before submission. No QNX-proprietary code or data is
included; QNX command references cite public QNX documentation.

## License

MIT — see [LICENSE](LICENSE).

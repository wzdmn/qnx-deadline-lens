# Codelab: Find a deadline miss in QNX 8.0 logs in 15 minutes

**You will:** generate a realistic (synthetic) QNX-style trace, run
QNX Deadline Lens on it, read the verdict, understand *why* the miss
happened (priority inversion), then learn how to capture the same data
from a real QNX 8.0 target (QEMU / Raspberry Pi 5) and gate CI on it.

**You need:** Python 3.10+. No QNX install for Steps 1–5.
**Time:** ~15 minutes. Steps 6–7 are the real-target extension.

> ⚠️ Sample data in this codelab is **synthetic** (seeded generator),
> imitating QNX log shapes. It is not captured from QNX hardware.

---

## Step 0 — Concepts in 60 seconds

- **Period**: how often a periodic thread is released (e.g. every 10 ms).
- **Jitter**: variation of that period. A 10 ms thread released at
  9.5 ms then 10.5 ms has 1 ms of jitter — downstream control math feels it.
- **Latency (response time)**: release → finish. **Deadline miss** =
  latency exceeds the deadline you promised the system.
- **Priority inversion**: a low-priority thread holds a mutex a
  high-priority thread needs. In QNX, priorities run 1–255 and
  **higher number = more important**. QNX mutexes support priority
  inheritance, which *bounds* inversion — so our tool says
  "**suspected** inversion" and shows the blocked time; you decide if
  your protocol already handles it.

**Checkpoint:** you can explain why "average latency looks fine" can
still hide a deadline miss. (Worst case is what real-time means.)

## Step 1 — Get the tool

```bash
git clone https://github.com/wzdmn/qnx-deadline-lens.git
cd qnx-deadline-lens
python3 -m unittest discover -s tests -v   # expect: 14 tests, OK
```

**Checkpoint:** tests pass with zero installs (stdlib only).

## Step 2 — Generate the synthetic trace

```bash
python3 generate_samples.py
head samples/synthetic_trace.csv
```

Three threads: `sensor_ctrl` (10 ms, prio 40, deadline 8 ms),
`control_loop` (20 ms, prio 30), `logger` (50 ms, prio 10). One
`sensor_ctrl` job is secretly sabotaged. Find it in Step 3.

**Checkpoint:** `samples/synthetic_trace.csv` and
`samples/synthetic_slog2info.txt` exist and are labelled SYNTHETIC.

## Step 3 — Run the lens

```bash
python3 qnx_deadline_lens.py samples/synthetic_trace.csv --synthetic \
    --out examples/report.html --json examples/report.json
```

Expected console line: `207 events, 3 threads, 1 miss(es), 1 suspected inversion(s)`.
Open `examples/report.html` in any browser (works offline).

**Checkpoint:** red verdict banner, per-thread table, jitter + worst-latency
SVG charts, one miss row, one inversion row naming `bus_mutex`,
holder `logger` (prio 10), waiter `sensor_ctrl` (prio 40).

## Step 4 — Read it like an engineer

Answer from the report (no peeking at the generator):

1. Which thread missed, by how many µs over its deadline?
2. Is its *jitter* the problem, or its *latency*? What distinguishes them?
3. The inversion row: how long was `sensor_ctrl` blocked, and does that
   explain the miss? What would priority inheritance change?
4. Why is `logger`'s worst latency not a miss despite being large?

<details><summary>Answers</summary>

1. `sensor_ctrl`, ~3.5 ms over its 8 ms deadline (worst latency ≈11.5 ms).
2. Latency. Jitter stays ~1 ms; one job's response time explodes.
3. ≈8.5 ms blocked on `bus_mutex` held by `logger` — yes, that is the
   miss. With inheritance, `logger` would temporarily run at prio 40,
   finish its critical section sooner, and bound the block.
4. Its deadline is 40 ms — deadlines are per-thread promises, not
   absolute speed contests.
</details>

## Step 5 — Try the slog2info format + CI gate

```bash
python3 qnx_deadline_lens.py samples/synthetic_slog2info.txt --synthetic --out /tmp/r2.html
python3 qnx_deadline_lens.py samples/synthetic_trace.csv --fail-on-miss --out /tmp/r3.html; echo "exit=$?"
```

Same verdict from text markers; `--fail-on-miss` exits **2**, so a CI job
fails the build the day a deadline regression lands. Experiment: edit
`generate_samples.py` (change the seed, remove the sabotage) and re-run —
watch the verdict turn green.

**Checkpoint:** exit code 2 on the sabotaged trace.

## Step 6 — Capture from a real QNX 8.0 target

On QEMU or Raspberry Pi 5 running QNX SDP 8.0 (commands from QNX 8.0 docs;
verify with `use <utility>` on your target):

```sh
# kernel trace (root; instrumented procnto ships with QNX)
tracelogger -f /dev/shmem/my_tracebuffer.kev -n 12 -w
traceprinter -f /dev/shmem/my_tracebuffer.kev -o trace.txt
slog2info > slog.txt
```

Or export CSV from the System Profiler (right-click dashboard →
*Export trace data to csv*). Then map columns to Deadline Lens CSV
(`timestamp_ns,thread,priority,event,resource,period_us,deadline_us`),
labelling your release/finish/lock events, and run Step 3 on real data.

Docs: tracelogger
<https://www.qnx.com/developers/docs/8.0/com.qnx.doc.neutrino.utilities/topic/t/tracelogger.html> ·
traceprinter
<https://www.qnx.com/developers/docs/8.0/com.qnx.doc.neutrino.utilities/topic/t/traceprinter.html> ·
System Profiler CSV
<https://www.qnx.com/developers/docs/8.0/com.qnx.doc.qnxtoolkit.user_guide/topic/using_the_system_profiler.html>

**Pitfall:** `slog2info` timestamps are coarse (QNX docs: seconds-level,
for sequencing). For µs analysis emit exact `t_ns=` markers from your app
(e.g. derived from `ClockCycles()`) or use kernel trace data:
<https://www.qnx.com/developers/docs/8.0/com.qnx.doc.neutrino.fastboot/topic/fb_measuring_bootup_time.html>

## Step 7 — Instrument your own threads

Emit markers at job boundaries and around shared mutexes (illustrative;
verify APIs against your SDP 8.0 headers):

```
t_ns=<ns> thread=sensor_ctrl prio=40 event=release period_us=10000 deadline_us=8000
t_ns=<ns> thread=sensor_ctrl prio=40 event=lock_wait resource=bus_mutex
t_ns=<ns> thread=sensor_ctrl prio=40 event=finish
```

Re-run the lens after every scheduling/mutex change; keep the HTML report
as a build artifact. **Done when:** your report is green *and* you can
state your worst-case latency per thread from data, not hope.

## Recap

You generated a trace, found a deadline miss, traced it to a suspected
priority inversion, gated CI on it, and know how to repeat all of it on
real QNX 8.0 hardware. Next: native `.kev` parsing (roadmap in README).

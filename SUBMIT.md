# Devpost submission — copy-paste fields (QNX Global Hackathon)

Deadline: Dec 15, 2026 14:00 EST. Category: **Developer Tooling & Host Tools**
(also enter CODELAB.md for Best Codelab/Tutorial if the form allows).

## Project name
QNX Deadline Lens

## Tagline (≤ ~80 chars)
Turn QNX 8.0 logs into a deadline verdict: jitter, misses, priority inversion.

## Description (paste)
QNX gives developers excellent capture tools — tracelogger, System Profiler,
slog2info — but answering "did any thread miss its deadline, by how much, and
was a low-priority thread holding the lock?" still means eyeballing timelines.

QNX Deadline Lens is a zero-dependency Python host tool that closes that gap.
Feed it a tracelogger/System-Profiler-style CSV export or slog2info-like text
with timing markers, and in one command it produces a self-contained HTML
report (inline SVG, works offline) with per-thread period jitter, mean/p95/
worst-case latency, every deadline miss with its overage, and suspected
priority inversions (higher-priority thread blocked on a resource held by a
lower-priority thread, with blocked time — flagged "suspected" because QNX
priority inheritance may already bound it). A --fail-on-miss mode exits 2, so
CI can gate on deadline regressions.

Honesty note: this is a host tool analyzing QNX software logs; it does not run
on QNX and was not run on QNX hardware/QEMU for this submission. Bundled
samples are synthetic (seeded generator, clearly labelled) imitating QNX log
shapes; the README and codelab document exactly how to capture real data on
QNX 8.0 (QEMU / Raspberry Pi 5) with tracelogger, traceprinter, System
Profiler CSV export and slog2info, citing QNX SDP 8.0 documentation.

Includes: CLI, synthetic sample generator, 14 unit tests, generated example
report, and a 15-minute step-by-step codelab (CODELAB.md) that teaches jitter,
deadlines and priority inversion hands-on.

## Built with
Python 3 (stdlib only), HTML/SVG, QNX SDP 8.0 log formats (tracelogger,
slog2info, System Profiler CSV)

## Try it out / repo
https://github.com/wzdmn/qnx-deadline-lens

## QNX version / target / toolchain (form field)
Targets QNX SDP 8.0 (QNX Everywhere). Host tool for Windows/macOS/Linux
(Python 3.10+, no installs) analyzing logs from QNX 8.0 targets including
QEMU and Raspberry Pi 5. No QNX toolchain required to build/run the tool;
capture commands for tracelogger/traceprinter/slog2info documented with
QNX 8.0 doc citations in README.

## Evidence of QNX connection
Host tool that analyzes QNX 8.0 software logs (tracelogger kernel traces,
System Profiler CSV, slog2info), models QNX priority semantics (1–255,
higher = more important) and priority-inheritance caveats. Sample data is
synthetic and labelled as such; not claimed as captured from hardware.

## AI-use disclosure
Built with AI assistance (Muse) during the submission period; code/tests/
docs AI-drafted, then executed and verified (14 unit tests pass, example
report generated) before submission.

## Video (<3 min, public YouTube) — script
- 0:00–0:15 Hook: "Your QNX thread missed its deadline. Which one, by how
  much, and who was holding the lock? Deadline Lens answers in one command."
  Show red verdict banner.
- 0:15–0:40 Problem: tracelogger/slog2info capture plenty; verdicts are manual.
- 0:40–1:20 Demo: clone, generate synthetic samples (say "synthetic, labelled"
  on camera), run CLI, open report: jitter chart, worst latency, the miss.
- 1:20–1:55 Root cause: inversion table — logger prio 10 holds bus_mutex,
  sensor_ctrl prio 40 blocked ~8.5 ms; inheritance caveat.
- 1:55–2:25 Real target path: tracelogger/traceprinter/slog2info commands
  (README), CI gate --fail-on-miss exit 2, codelab mention.
- 2:25–2:45 Close: MIT, zero deps, repo URL on screen. Total ≈2:45.
Record terminal + browser only; no QNX hardware footage claimed.

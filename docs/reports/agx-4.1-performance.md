# AGX 4.1 — performance

## Where these numbers come from
**Measured** = timed or read from the OS on this machine (Arch, i9-12900H, 32 GB), by `tools/perf.py`, `tools/perf_chat.py`, `tools/voice_bench.py`.
Browser numbers are from **headless Chromium with software rendering (SwiftShader)**.
**The NVIDIA RTX 3070 Ti at 240 Hz was NOT used for any browser measurement.** Nothing below validates the opening
animation or any frame rate on the real GPU or the real 240 Hz display; that has to be looked at in your own Chrome.
There are no calculated estimates in this report except where marked "estimate".

## Web app (measured, software rendering)
| Metric | Result |
|---|---|
| Payload | index.html 59 KB (13.6 KB gzip), app.js 313 KB (97 KB gzip), app.css 165 KB (37 KB gzip) |
| DOMContentLoaded / load / first contentful paint (median of 7, reduced motion) | 380 / 598 / 396 ms |
| JS heap after load | 3.2 MB |
| Full render of a 300-message chat with 75 code blocks (3,900 nodes) | 77 ms → **16–22 ms** after `content-visibility:auto` on messages |
| Cost of one streamed chunk in that chat | 0.9 ms (p95 1.0–1.3 ms) |
| Scrolling that chat | median 16.7 ms/frame, p95 16.8 ms, worst 50 ms |
| Dashboard process, idle | 104 MB RSS, 0.0% CPU over 10 s |
| Code colouring | 14.5 ms for 52 KB of Python; pathological inputs < 2 ms |

## Opening animation (measured earlier, software rendering, 3 warm runs)
First frame at 297–341 ms; ring lock 1.34–1.44 s; leaves at 2.85–2.90 s; median frame 17–33 ms, worst 183–367 ms.
Old code, warm: leave at 2.66–2.77 s, median frame 50 ms. On a cold first load the old opening stalled 5.1 s; the new one's worst frame was 0.49 s.
CPU throttled 4× and 8×: old and new were not materially different. Canvas work is capped (~2.1 MP, drawn every other frame above ~180 Hz).
Real-GPU behaviour at 240 Hz: **unmeasured**.

## Voice (measured)
Whisper 0.13–0.15 s per phrase; Kokoro about real time on CPU. See the voice report.

## Findings
- The slow stage of a spoken reply is text-to-speech, not recognition.
- A mistaken first reading of mine ("streaming a long chat takes 75 ms per chunk") was an artefact of redrawing a non-streamed message; it is not a defect.
- GPU fallback, memory growth over hours, and cold-start of the production service were not measured.

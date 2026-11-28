# Feature Specification: Export

## Overview

The Race Video Extractor exports up to five of the fastest runs from one recording. A run contains a requested number of consecutive laps. A crossing is a timestamp where the racer passes the start/finish line. Each exported clip shows the run, with labels for the start, intermediate laps, and finish.

Start the interactive reviewer with one command. Use the original recording and its on-screen clock to establish the gate and verify crossings. The reviewer manages the crossing file and can export MP4 clips in the same session. The existing automatic and reviewed command-line modes remain available.

## Functional Requirements

- **FR-01 — Automatic export.** When the operator exports without providing reviewed crossings, rank and render runs from automatic crossings. Automatic crossings can include unverified matches.
- **FR-02 — Reviewed export.** When the operator supplies reviewed crossing times, use them in chronological order without detecting crossings again. Require at least two distinct, valid timestamps within the recording.
- **FR-03 — Review without rendering.** When the operator requests a scan or advisory review without export, do not render clips. Advisory results do not count as reviewed crossings.
- **FR-04 — Eligible runs.** Each lap spans two adjacent crossings. A candidate run of `N` back-to-back laps uses `N+1` consecutive crossings without skipping any. One lap needs two crossings. Candidate runs can share crossings. A run is eligible when every lap meets any applicable duration limits, including the endpoints. Automatic mode defaults to 55% and 160% of the reference lap duration. Reviewed mode does not impose either limit unless the operator supplies it.
- **FR-05 — Ranking.** Rank eligible runs by elapsed time from first to last crossing, shortest first. Break ties by earlier start time. Export at most five runs. If fewer qualify, report the count and do not duplicate runs. Zero eligible runs is a successful result with no new clips.
- **FR-06 — Clip boundaries.** Start the clip three seconds before the first crossing or at the start of the source, whichever is later. End it three seconds after the final crossing. If the source ends sooner, hold its last video frame for the remaining time. Keep source audio when present and pad its tail with silence as needed. Accept sources with no audio.
- **FR-07 — Labels and elapsed times.** Show `Start` at the first crossing, `Lap  MM:SS.mmm` at each intermediate crossing, and `End  MM:SS.mmm` at the last crossing. Show each label for three seconds near the top center. Stack labels when their display times overlap. Each lap label shows time since the previous crossing. The end label shows the full run time. Lead-in and tail time do not count toward either.
- **FR-08 — Output files.** Write each clip beside the source as `<source-stem>_race_top<two-digit rank>_<N>lap_<MM>m<SS.mmm>s.mp4`. Do not modify the source. Replace an exact-name clip only after the new clip renders successfully. Leave differently named clips from earlier runs in place.
- **FR-09 — Render failure.** If rendering fails, the command must report the error and exit with status `1`. It must not publish the failed clip or replace an existing clip at that path. Already published clips remain. The command does not attempt later clips after the failure.

- **FR-10 — Start review.** Let the operator select the original recording in a file dialog and optionally open it in the system default player. No annotated screenshot or input CSV is required. Let the operator select the clock area on a frame from the recording.
- **FR-11 — Label the gate.** Prompt for two or more on-screen `HH:MM:SS` crossings in playback order, including across midnight. The first two must be consecutive passes through the same gate in the same direction. Use all supplied crossings as scan examples. Show an actionable error when the clock cannot be read or the labels cannot be placed in order. Clock labels identify a second, not the exact crossing frame.
- **FR-12 — Verify candidates.** Present scan candidates in video order with approximate clock times and video offsets. Let the operator confirm, reject, correct by clock time, or add missed crossings. Allow the operator to reopen the source. At the operator's request, ask local Qwen for advice on the current candidate. Show the verdict and any proposed adjustment; apply it only if the operator accepts it. Manual review remains available if the model is unavailable.
- **FR-13 — Save and optionally export.** Show the final ordered list and require approval before saving. Save at least two distinct crossings to a reviewed CSV beside the recording without requiring file edits. Offer export in the same session and prompt for the number of laps. Do not export without approval.

## User Scenarios

1. **P1 — Review and export from the original recording.** The operator opens the recording, labels the gate using its clock, and checks the results. Missing a crossing can make two laps look like one.
   - **Given** only the original recording, **when** the operator supplies ordered clock labels, verifies two consecutive crossings, and requests one lap, **then** the reviewer saves the crossing list and exports one clip without requiring a file edit or another command.
2. **P2 — Ask for help without exporting.** The operator asks Qwen about an uncertain candidate and decides whether to keep it.
   - **Given** a candidate under review, **when** Qwen suggests a later frame and the operator declines it, **then** that suggestion does not change the candidate and no clip is rendered unless the operator requests export.
3. **P3 — Retry after a render failure.** The second clip fails after the first is published.
   - **Given** an existing second destination, **when** the second render fails, **then** the first clip remains, the second destination is unchanged, and the third clip is not attempted.

## Success Criteria

- **SC-01.** Test at least six eligible runs, including runs that share crossings and runs with equal durations. Verify that ranking returns exactly the expected five. Verify that zero eligible runs produces no clips and reports zero.
- **SC-02.** Provide reviewed crossings out of order and confirm that export uses them in chronological order without detection. Confirm that duplicate or out-of-range crossing times are rejected. Confirm zero MP4s in scan-only and vision review modes.
- **SC-03.** With known crossing times, verify output duration, label text and timing, stacked labels, and the final frame hold to the precision of the source timestamps. Check a source with audio and one without it. Millisecond display is not a guarantee of millisecond detection accuracy.
- **SC-04.** Compare the source before and after export. Confirm it is unchanged and clips appear beside it with the expected names. Force the second render to fail and verify status `1`, no replacement at that destination, and no loss of the first clip.

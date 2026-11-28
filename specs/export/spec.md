# Feature Specification: Export

## Overview

The Race Video Extractor exports up to five of the fastest runs from one recording. A run contains a requested number of consecutive laps. A crossing is a timestamp where the racer passes the start/finish line. Each exported clip shows the run, with labels for the start, intermediate laps, and finish.

This spec documents existing behavior. Export starts with automatic crossing candidates or a list of crossings the operator has reviewed. How the extractor detects crossings and how the optional vision model reviews them are out of scope. The export produces MP4 clips.

## Functional Requirements

- **FR-01 — Automatic export.** When the operator exports without providing reviewed crossings, rank and render runs from automatic crossings. Automatic crossings can include unverified matches.
- **FR-02 — Reviewed export.** When the operator supplies reviewed crossing times, use them in chronological order without detecting crossings again. Require at least two distinct, valid timestamps within the recording.
- **FR-03 — Review without rendering.** When the operator requests a scan or advisory review without export, do not render clips. Advisory results do not count as reviewed crossings.
- **FR-04 — Eligible runs.** For `N` laps, consider every window of `N+1` consecutive entries in the ordered crossing list. Windows may overlap. Each lap in a run must satisfy the inclusive minimum and maximum duration limits. Automatic mode defaults to 55% and 160% of the reference lap duration. Reviewed mode does not impose either limit unless the operator supplies it.
- **FR-05 — Ranking.** Rank eligible runs by elapsed time from first to last crossing, shortest first. Break ties by earlier start time. Export at most five runs. If fewer qualify, report the count and do not duplicate runs. Zero eligible runs is a successful result with no new clips.
- **FR-06 — Clip boundaries.** Start the clip three seconds before the first crossing or at the start of the source, whichever is later. End it three seconds after the final crossing. If the source ends sooner, hold its last video frame for the remaining time. Keep source audio when present and pad its tail with silence as needed. Accept sources with no audio.
- **FR-07 — Labels and elapsed times.** Show `Start` at the first crossing, `Lap  MM:SS.mmm` at each intermediate crossing, and `End  MM:SS.mmm` at the last crossing. Show each label for three seconds near the top center. Stack labels when their display times overlap. Each lap label shows time since the previous crossing. The end label shows the full run time. Lead-in and tail time do not count toward either.
- **FR-08 — Output files.** Write each clip beside the source as `<source-stem>_race_top<two-digit rank>_<N>lap_<MM>m<SS.mmm>s.mp4`. Do not modify the source. Replace an exact-name clip only after the new clip renders successfully. Leave differently named clips from earlier runs in place.
- **FR-09 — Render failure.** If rendering fails, the command must report the error and exit with status `1`. It must not publish the failed clip or replace an existing clip at that path. Already published clips remain. The command does not attempt later clips after the failure.

## User Scenarios

1. **Export reviewed clips.** An operator checks automatic candidates against the recording. They provide the confirmed crossing times and request three laps. The extractor ranks runs that use four consecutive reviewed crossings without rescanning. The operator must check for missing or false crossings: a missing entry can make two laps appear to be one.
2. **Review first.** An operator requests a scan or optional vision review. They can inspect the results without exporting clips. They can also run automatic export directly, but the resulting clip boundaries are not verified.
3. **Retry after a render failure.** The second clip fails after the first is published. The first clip remains, the second destination stays as it was, and the third clip is not attempted. On a successful rerun, clips with the same names are replaced.

## Success Criteria

- **SC-01.** Use at least six qualifying windows, including overlapping windows and equal-duration runs. Compare the five selected runs with an independently calculated order. In a second fixture with no eligible windows, confirm that the command reports zero and writes no clips.
- **SC-02.** Provide reviewed crossings out of order and confirm that export uses them in chronological order without detection. Confirm that duplicate or out-of-range crossing times are rejected. Confirm zero MP4s in scan-only and vision review modes.
- **SC-03.** With known crossing times, verify output duration, label text and timing, stacked labels, and the final frame hold to the precision of the source timestamps. Check a source with audio and one without it. Millisecond display is not a guarantee of millisecond detection accuracy.
- **SC-04.** Compare the source before and after export. Confirm it is unchanged and clips appear beside it with the expected names. Force the second render to fail and verify status `1`, no replacement at that destination, and no loss of the first clip.

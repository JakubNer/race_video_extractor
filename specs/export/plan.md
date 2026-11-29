# Implementation Plan: Interactive Export Review

**Feature**: [spec.md](spec.md) | **Branch**: `main`

## Summary

Add a terminal reviewer that takes an original recording and elapsed crossing times from the player. Keep playback in the Windows default player. Save an operator-approved crossing CSV and optionally export clips in the same session. Use the same elapsed time format for batch scans.

## Technical Context

- **Runtime**: Python 3.11 x64 on Windows. PowerShell remains the setup and launch shell.
- **Desktop**: Tkinter provides the file dialog. `os.startfile` opens the selected source with its Windows file association. The player does not send its position back to the reviewer.
- **Time input and detection**: The operator enters elapsed `HH:MM:SS` for examples, corrections, and additions. OpenCV and NumPy match approaches. The first two examples define the reference lap duration; the scan uses all examples.
- **Optional review**: A local Qwen vision model in LM Studio gets an OpenCV contact sheet over the existing loopback HTTP API. Model advice is not proof and cannot save or export anything.
- **Export**: The existing `imageio-ffmpeg` executable renders the ranked runs with source audio where present. Python's `csv` and `pathlib` save a `video_seconds` file beside the source with an atomic replacement.
- **Validation**: `unittest` covers pipeline behavior with mocked inputs and desktop/model boundaries, plus real detection and FFmpeg on generated video. A Windows playback and local Qwen smoke test require an interactive desktop and a loaded model.

## Constitution Check

The project constitution is still the bundled template and does not define project-specific gates. Use the repository's existing setup, tests, and dependencies. No new third-party dependency is required.

## Project Structure and Design

- `race_reviewer.py`: File selection, player launch, elapsed-time prompts, candidate decisions, and approved CSV output. Cancel without saving if the operator does not approve the list.
- `race_extractor.py`: Share the ranking, reporting, and render loop with the reviewer. Do not rescan approved crossings or impose the automatic lap limits on them.
- `vision_review.py`: Reuse the per-candidate image and response parser. Show a proposed end of the crossing bracket as an option, never as a silent edit.
- `test_race_reviewer.py`, `test_race_extractor.py`: Verify interactive decisions, saved CSV compatibility, failure handling, and legacy export.
- `README.md`: Document the one-command flow, elapsed-time formats, and model setup.

## Validation Evidence

- Automated tests cover elapsed-time entry, correction, cancellation, CSV output, and export. Batch tests cover the elapsed-time command, scan bypass for reviewed CSVs, and FFmpeg rendering.
- Manual smoke check: launch the reviewer, open a real recording in the default player, enter two elapsed crossing times, and save a one-lap review. Ask a loaded Qwen vision model about a candidate and verify that declining its proposal preserves the original time.

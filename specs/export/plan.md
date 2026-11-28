# Implementation Plan: Interactive Export Review

**Feature**: [spec.md](spec.md) | **Branch**: `main`

## Summary

Add a terminal reviewer that takes an original recording and on-screen crossing labels. Keep playback in the Windows default player. Save an operator-approved crossing CSV and optionally export clips in the same session. Keep the existing batch interface.

## Technical Context

- **Runtime**: Python 3.11 x64 on Windows. PowerShell remains the setup and launch shell.
- **Desktop**: Tkinter provides the native file dialog. `os.startfile` opens the selected source with its Windows file association. OpenCV provides the clock rectangle selector on a decoded frame. The player does not send its position back to the reviewer.
- **Clock and detection**: Tesseract 5 reads the selected clock area. OpenCV and NumPy calibrate the 24-hour clock, locate each labelled second, and match approaches. The first two examples define the reference lap duration; all examples train the scan. OCR resolves a displayed second, not the frame where the racer passes the gate.
- **Optional review**: A local Qwen vision model in LM Studio gets an OpenCV contact sheet over the existing loopback HTTP API. Model advice is not proof and cannot save or export anything.
- **Export**: The existing `imageio-ffmpeg` executable renders the ranked runs with source audio where present. Python's `csv` and `pathlib` save a `video_seconds` file beside the source with an atomic replacement.
- **Validation**: `unittest` covers pipeline behavior with mocked inputs and desktop/model boundaries, plus real OCR and FFmpeg on generated video. A Windows playback and local Qwen smoke test require an interactive desktop and a loaded model.

## Constitution Check

The project constitution is still the bundled template and does not define project-specific gates. Use the repository's existing setup, tests, and dependencies. No new third-party dependency is required.

## Project Structure and Design

- `race_reviewer.py`: File selection, player launch, clock-area selection, terminal prompts, candidate decisions, and approved CSV output. Cancel without saving if the operator does not approve the list.
- `clock_ocr.py`: Expose clock calibration separately from locating a clock second. Reuse calibration for corrections and additions. Resolve midnight wrap within a recording shorter than 24 hours.
- `race_extractor.py`: Share the ranking, reporting, and render loop with the reviewer. Do not rescan approved crossings or impose the automatic lap limits on them.
- `vision_review.py`: Reuse the per-candidate image and response parser. Show a proposed end of the crossing bracket as an option, never as a silent edit.
- `test_race_reviewer.py`, `test_race_extractor.py`: Verify interactive decisions, saved CSV compatibility, failure handling, and legacy export.
- `README.md`: Document the one-command flow, clock limits, and model setup.

## Validation Evidence

- The automated suite passes on Windows with Python 3.11. It includes clock lookup with real Tesseract and clip rendering with real FFmpeg on generated video.
- Manual smoke check still pending: launch the reviewer from PowerShell, select a real recording, open it in the default player, select the clock area, and save a one-lap review. Ask a loaded Qwen vision model about a candidate and verify that declining its proposal preserves the original time.

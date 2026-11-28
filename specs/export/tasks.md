# Tasks: Interactive Export Review

## Phase 1: Setup
- [x] [T001] Define the reviewer workflow and observable checks in `specs/export/spec.md` and `specs/export/plan.md`.

## Phase 2: Foundations
- [x] [T002] Separate OCR calibration from clock-label location in `clock_ocr.py` and share reviewed export in `race_extractor.py`.

## Phase 3: P1 — Review and export
- [x] [T003] Implement recording selection, playback, clock-area selection, gate examples, and manual candidate decisions in `race_reviewer.py`.
- [x] [T004] Save approved crossings and offer export without rescanning in `race_reviewer.py`. Cover ordered labels, corrections, missing crossings, cancellation, and one-lap export in `test_race_reviewer.py`.

## Phase 4: P2 — Optional Qwen advice
- [x] [T005] Reuse the local model interface in `race_reviewer.py`. Test accepting, declining, and unavailable model responses in `test_race_reviewer.py`.

## Phase 5: P3 — Render failure
- [x] [T006] Verify that the shared render loop stops on failure and preserves existing clips in `test_race_extractor.py`.

## Phase 6: Polish
- [x] [T007] Document launch and limitations in `README.md`. Run the automated suite and record remaining desktop and model smoke checks in `specs/export/plan.md`.

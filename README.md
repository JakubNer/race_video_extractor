# Race Video Extractor

Find the fastest **up to five continuous runs of N consecutive laps** in a single recording. Runs may overlap. The extractor uses a local Tesseract OCR model to read the HUD clock and OpenCV to match the approach to the start/finish line. FFmpeg renders review clips with source audio (if present). The baseline runs offline after setup without a GPU, LM Studio, or a remote API. Optional local Qwen review adds a second opinion before manual verification. See the [data-flow diagram](race-data-flow.svg) for data shapes and decision points.

## Setup on Windows

1. Install [Python 3.11 x64](https://www.python.org/downloads/windows/). Enable **Add Python to PATH** or pass its full executable path as `-PythonCommand` below.
2. In PowerShell, open this project folder and run:

   ```powershell
   .\Setup-RaceExtractor.ps1 -InstallTesseract
   ```

   This uses Windows Package Manager to install [UB Mannheim's Tesseract 5](https://github.com/UB-Mannheim/tesseract/wiki) with its standard English OCR data. If you don't have `winget`, download and install Tesseract from that link, include English (`eng.traineddata`), then run ` .\Setup-RaceExtractor.ps1` without the switch. The extractor checks `PATH` and `C:\Program Files\Tesseract-OCR`; for a nonstandard install, set `$env:TESSERACT_CMD = 'C:\path\to\tesseract.exe'`. If PowerShell blocks the setup script, use `powershell -NoProfile -ExecutionPolicy Bypass -File .\Setup-RaceExtractor.ps1` (append `-InstallTesseract` if needed).
3. The setup script installs pinned [NumPy](https://pypi.org/project/numpy/), [OpenCV](https://pypi.org/project/opencv-python/), and [imageio-ffmpeg](https://pypi.org/project/imageio-ffmpeg/) into `.venv` from PyPI. The last package supplies FFmpeg; no separate FFmpeg install is needed on Windows x64. Labels use Windows' Arial font.

## Run the interactive reviewer

From the project folder, start the reviewer once:

```powershell
& .\.venv\Scripts\python.exe .\race_reviewer.py
```

1. Choose the original recording. Select **y** to open it in the default video player for that file type.
2. Return to the terminal. Follow the prompt to select a source frame, then draw a box around the on-screen clock digits. No annotated screenshot is needed.
3. Enter at least two gate crossings in playback order using the **on-screen** `HH:MM:SS`, not the player's elapsed time. The first two must be consecutive passes through the same gate in the same direction. Add more examples if you have them. Enter times one at a time or as a comma-separated list, such as `14:55:07,14:56:07,14:57:05`.
4. Review the scan candidates in order. Keep, reject, or correct each time. You can reopen the video from the prompt. Add any missed crossings before finishing. If [local Qwen is available](#optional-local-vision-review-with-lm-studio), press **q** at a candidate for advice. A proposed adjustment is used only if you accept it and keep the crossing.
5. Approve the final list. The reviewer saves `<source-stem>_race_reviewed_crossings.csv` beside the recording. To export now, choose the number of back-to-back laps per clip. One lap needs two crossings, and three laps need four. No second command or CSV editing is required.

The reviewer expects a continuous clock and a recording shorter than 24 hours. Clock labels identify a second, not the exact crossing frame. Always check for missing or extra crossings before export.

## Batch commands

```powershell
$folder = 'C:\Users\jakub\Videos\Radeon ReLive\Star Citizen'
$video = Join-Path $folder 'Star Citizen_2026.11.27-06.54.mp4'
$reference = Join-Path $folder 'time_reference.png'
```

For unattended scans, use the batch extractor. For example, run an advisory review with [LM Studio set up](#optional-local-vision-review-with-lm-studio) and the model loaded as `race-vision`:

```powershell
& .\.venv\Scripts\python.exe .\race_extractor.py $video $reference '14:55:07' '14:56:07' 1 --lm-studio-model race-vision
```

Without LM Studio, use `--scan-only` instead and review the candidates yourself. Either way, check the original footage and export using [`--crossings-csv`](#review-and-tune-detection). Omitting both flags runs the automatic export path, which can render an unverified match as a crossing.

The five required inputs, in order:

1. Original video file (constant-frame-rate MP4 recommended).
2. JPG or PNG screenshot with a solid red arrow pointing toward the clock, without covering its digits. A full-frame screenshot from the recording is best. Cropped or resized screenshots can also work if nearby static HUD text can be matched.
3. On-screen `HH:MM:SS` when the ship crosses the start line.
4. On-screen `HH:MM:SS` when it next crosses that same line. Pick consecutive crossings in the same direction.
5. Number of **consecutive** laps in each clip. Change `1` to `2` to rank two-lap runs, for example.

Output goes next to the source. Example: `Star Citizen_2026.11.27-06.54_race_top01_1lap_00m59.641s.mp4`. Each clip starts up to three seconds before the first crossing. At the crossing frames, the top-centered labels show `Start`, then `Lap  MM:SS.mmm` for each intermediate crossing (the just-completed lap), and `End  MM:SS.mmm` at the final crossing (the total run time). Each label stays up for three seconds; labels stack if crossings are less than three seconds apart. The script uses remaining footage after the finish and holds the last frame if the source ends before the `End` label completes. Lead-in and post-finish footage do not count toward lap times. Exact matching output names are replaced on reruns; differently named older results remain. The original is not overwritten.

## Review and tune detection

The script learns about 2.5 seconds of approach footage from each reference, looks for similar sequences at several speeds, then refines candidate crossings at frame cadence. It writes `<source-stem>_race_crossings.csv` with video offsets and match scores. Those scores are similarities, not probabilities. Times are displayed with milliseconds, but are limited by the video frame rate and the accuracy of the crossing detection. An on-screen clock only identifies a second; the first readable frame of that second is an approximation, not a guarantee of the exact crossing. Edited footage, moving or hidden HUDs, variable frame rate, a different racing line, and similar scenery elsewhere can all affect results.

- `--scan-only`: write and review the CSV without rendering.
- `--clock-roi 1847,95,46,14`: manually select clock pixels as `X,Y,W,H` (example for the supplied 1920×1080 source).
- `--video-times`: interpret inputs 3 and 4 as elapsed video seconds or `HH:MM:SS.mmm` instead of using OCR. Keep the screenshot argument as a placeholder. Use this to supply frame-checked references.
- `--scene-roi X,Y,W,H`: constrain matching to the part of the frame showing a distinctive landmark rather than the cockpit or HUD.
- `--threshold 0.65`: raise the default (`0.57`) for false positives or lower it for missed crossings. `--approach 3` changes the approach duration in seconds.
- `--min-lap 45 --max-lap 80`: bound plausible single-lap durations. Automatic mode defaults to 55–160% of the reference lap duration. Set the minimum below the fastest plausible lap; the detector also uses it to suppress duplicate matches.

For final results, copy the automatic CSV to `reviewed.csv`, then add, remove, or fix rows in the `video_seconds` column after checking the source footage. For frame-accurate labels, enter the timestamp of each frame where the ship crosses the line. For example, remove a candidate at the end of a recording if the ship never actually crossed. Export without rescanning:

```powershell
& .\.venv\Scripts\python.exe .\race_extractor.py $video $reference '14:55:07' '14:56:07' 2 --crossings-csv .\reviewed.csv
```

Reviewed mode uses the supplied crossings directly and only applies lap bounds if specified. Review is important: if a crossing is missed, a long interval between matches can otherwise be mistaken for one lap. The extractor exports fewer than five rather than duplicating runs.

### Optional: local vision review with LM Studio

1. Install [LM Studio](https://lmstudio.ai/download). In Discover, download an image-capable model, such as **Qwen3.6 27B Q4_K_M** if it fits your machine. If it's already in My Models, no download is needed.
2. Load the model and start the local server from the Developer tab, or use the LM Studio CLI in PowerShell:

   ```powershell
   lms load qwen/qwen3.6-27b --identifier race-vision --context-length 8192 --yes
   lms server start --port 1234
   (Invoke-RestMethod 'http://127.0.0.1:1234/v1/models').data.id
   ```

3. In the interactive reviewer, press **q** on a candidate and enter the loaded model ID. Press Enter to use `race-vision`. The interactive reviewer connects to port 1234. To run a batch advisory review instead, pass the model ID on the command line:

   ```powershell
   & .\.venv\Scripts\python.exe .\race_extractor.py $video $reference '14:55:07' '14:56:07' 3 --lm-studio-model race-vision
   ```

   If the server uses a different port, add `--lm-studio-port PORT`. The extractor sends contact sheets only to `127.0.0.1`.

Qwen is optional because it can help narrow down what to inspect, but it is not required to verify a crossing by hand and is not reliable enough to approve exports. On the 85X recording it rejected an unfinished pass and bracketed one real crossing, but missed other real crossings.

Vision review samples approximately twice per second in a window of up to five seconds before and after each automatic candidate. It writes `<source-stem>_race_vision_review.csv` with the model's verdict, a possible before/after bracket, and its reason. It can misidentify a crossing or overlook one, and it does not search for crossings the automatic scan missed. It **never exports clips**. Check the original footage at frame cadence, record only confirmed crossings in a separate CSV with a `video_seconds` column, then run `--crossings-csv` without `--lm-studio-model`. A three-lap clip needs four confirmed consecutive crossings.

## Distribute the project

Share the project source or ZIP these files: `README.md`, `race-data-flow.svg`, `Setup-RaceExtractor.ps1`, `requirements.txt`, `race_reviewer.py`, `race_extractor.py`, `clock_ocr.py`, `vision_review.py`, and optionally `test_race_reviewer.py` and `test_race_extractor.py`. Do not copy `.venv` or distribute personal footage or logs. Recipients follow the same setup instructions. For an offline Windows x64/Python 3.11 install, download the Python and Tesseract installers on a connected machine and prepare wheels in the project folder using:

```powershell
& .\.venv\Scripts\python.exe -m pip download --only-binary=:all: -r .\requirements.txt -d .\wheelhouse
```

Transfer the installers and `wheelhouse` with the project. Install Python and Tesseract from those installers, then run `.\Setup-RaceExtractor.ps1 -Wheelhouse .\wheelhouse`. Do not use `-InstallTesseract` offline.

Run automated checks with `& .\.venv\Scripts\python.exe -m unittest -v`.

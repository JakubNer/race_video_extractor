# Race Video Extractor

Find the fastest **up to five continuous runs of N consecutive laps** in a single recording. Runs may overlap. OpenCV matches the approach to the start/finish line. Both interfaces use elapsed time from the video player. FFmpeg renders review clips with source audio (if present). The baseline runs offline after setup without a GPU, LM Studio, or a remote API. An optional local vision model gives a second opinion before manual review. See the [data-flow diagram](race-data-flow.svg) for data shapes and decision points.

## Setup on Windows

1. Install [Python 3.11 x64](https://www.python.org/downloads/windows/). Enable **Add Python to PATH** or pass its full executable path as `-PythonCommand` below.
2. In PowerShell, open this project folder and run:

   ```powershell
   .\Setup-RaceExtractor.ps1
   ```

   If PowerShell blocks the setup script, use `powershell -NoProfile -ExecutionPolicy Bypass -File .\Setup-RaceExtractor.ps1`.
3. The setup script installs pinned [NumPy](https://pypi.org/project/numpy/), [OpenCV](https://pypi.org/project/opencv-python/), and [imageio-ffmpeg](https://pypi.org/project/imageio-ffmpeg/) into `.venv` from PyPI. The last package supplies FFmpeg; no separate FFmpeg install is needed on Windows x64. Labels use Windows' Arial font.

## Run the interactive reviewer

From the project folder, start the reviewer once:

```powershell
& .\.venv\Scripts\python.exe .\race_reviewer.py
```

1. Choose the original recording. Press **Enter** to open it in the default video player, or type **n** to skip.
2. Pause at each gate crossing. Read the elapsed time from the video playback controls. Enter it as `HH:MM:SS` for examples, corrections, and missed crossings. For example, enter `00:00:15, 00:01:15` if those are the actual crossings. The first two times must mark consecutive passes through the same gate in the same direction. Add more examples in playback order if you have them. Enter times one at a time or as a comma-separated list. Press **Enter** on a blank line when you have no more examples.
3. At the one-time [vision model prompt](#optional-local-vision-review-with-lm-studio), press **Enter** for `race-vision`, enter another model ID, or type **n** to skip. The reviewer scans the recording and shows progress as the model reviews the candidates. If LM Studio is unavailable, the reviewer continues to manual review.
4. Review the sorted candidates and any model advice. Keep, reject, or correct each time. Press **s** to select a suggested time, then **k** to keep it. Press **l** to list the current times and their status. You can reopen the video and add missed crossings.
5. Approve the final list. The reviewer saves `<source-stem>_race_reviewed_crossings.csv` beside the recording. To export now, choose the number of back-to-back laps per clip. One lap needs two crossings, and three laps need four. No second command or CSV editing is required.

Use the current position on the playback timeline, measured from `00:00:00` at the start of the recording. Do not use the `ServerTime` overlay, total duration, or remaining time. Always check for missing or extra crossings before export.

## Batch commands

```powershell
$folder = 'C:\Users\jakub\Videos\Radeon ReLive\Star Citizen'
$video = Join-Path $folder 'Star Citizen_2026.11.27-06.54.mp4'
```

For unattended scans, use the batch extractor. For example, run an advisory review with [LM Studio set up](#optional-local-vision-review-with-lm-studio) and the model loaded as `race-vision`:

```powershell
& .\.venv\Scripts\python.exe .\race_extractor.py $video '00:00:15' '00:01:15' 1 --lm-studio-model race-vision
```

Without LM Studio, use `--scan-only` instead and review the candidates yourself. Either way, check the original footage and export using [`--crossings-csv`](#review-and-tune-detection). Omitting both flags runs the automatic export path, which can render an unverified match as a crossing.

For a batch scan, read both crossing times from the video playback controls. Supply these four inputs in order:

1. Original video file (constant-frame-rate MP4 recommended).
2. Elapsed `HH:MM:SS` at the first crossing.
3. Elapsed `HH:MM:SS` at the next crossing of the same line in the same direction.
4. Number of **consecutive** laps in each clip. Change `1` to `2` to rank two-lap runs, for example.

Output goes next to the source. Example: `Star Citizen_2026.11.27-06.54_race_top01_1lap_00m59.641s.mp4`. Each clip starts up to three seconds before the first crossing. At the crossing frames, the top-centered labels show `Start`, then `Lap  MM:SS.mmm` for each intermediate crossing (the just-completed lap), and `End  MM:SS.mmm` at the final crossing (the total run time). Each label stays up for three seconds; labels stack if crossings are less than three seconds apart. The script uses remaining footage after the finish and holds the last frame if the source ends before the `End` label completes. Lead-in and post-finish footage do not count toward lap times. Exact matching output names are replaced on reruns; differently named older results remain. The original is not overwritten.

## Review and tune detection

The script learns about 2.5 seconds of approach footage from each reference, looks for similar sequences at several speeds, then refines candidate crossings at frame cadence. It writes `<source-stem>_race_crossings.csv` with video offsets and match scores. Those scores are similarities, not probabilities. Times are displayed with milliseconds, but are limited by the video frame rate and the accuracy of the crossing detection. The crossing examples specify whole seconds. Check the results against the footage. Edited footage, variable frame rate, a different racing line, and similar scenery elsewhere can affect results.

- `--scan-only`: write and review the CSV without rendering.
- `--scene-roi X,Y,W,H`: constrain matching to the part of the frame showing a distinctive landmark rather than the cockpit or HUD.
- `--threshold 0.65`: raise the default (`0.57`) for false positives or lower it for missed crossings. `--approach 3` changes the approach duration in seconds.
- `--min-lap 45 --max-lap 80`: bound plausible single-lap durations. Automatic mode defaults to 55–160% of the reference lap duration. Set the minimum below the fastest plausible lap; the detector also uses it to suppress duplicate matches.

For final results, copy the automatic CSV to `reviewed.csv`, then add, remove, or fix rows in the `video_seconds` column after checking the source footage. For frame-accurate labels, enter the timestamp of each frame where the ship crosses the line. For example, remove a candidate at the end of a recording if the ship never actually crossed. Export without rescanning:

```powershell
& .\.venv\Scripts\python.exe .\race_extractor.py $video 2 --crossings-csv .\reviewed.csv
```

Reviewed mode uses the supplied crossings directly and only applies lap bounds if specified. Review is important: if a crossing is missed, a long interval between matches can otherwise be mistaken for one lap. The extractor exports fewer than five rather than duplicating runs.

### Optional: local vision review with LM Studio

1. Install [LM Studio](https://lmstudio.ai/download). In Discover, download an image-capable model, such as **Qwen3.6 27B Q4_K_M** if it fits your machine. If it's already in My Models, no download is needed.
2. In the LM Studio Developer tab, load the model and start the local server on port `1234`. Or use the LM Studio CLI in PowerShell:

   ```powershell
   lms load qwen/qwen3.6-27b --identifier race-vision --context-length 8192 --yes
   lms server start --port 1234
   (Invoke-RestMethod 'http://127.0.0.1:1234/v1/models').data.id
   ```

3. At the reviewer's one-time model prompt, enter the loaded model ID. Qwen is an example, not a requirement. The model must accept image inputs through LM Studio's local API.

Both commands use `127.0.0.1:1234` by default. If you start the server on a different port, pass the same port with `--lm-studio-port PORT`. For an Explorer launch, you can set the user environment variable `RACE_LM_STUDIO_PORT` and restart Explorer so it picks up the change.

To run a batch advisory review instead, pass the model ID on the command line:

   ```powershell
   & .\.venv\Scripts\python.exe .\race_extractor.py $video '00:00:15' '00:01:15' 3 --lm-studio-model race-vision
   ```

The model only gives advice. On the 85X recording, Qwen rejected an unfinished pass and bracketed one real crossing, but missed others. The reviewer does not automatically reject candidates, change times, or approve exports based on model advice.

Vision review samples approximately twice per second in a window of up to five seconds before and after each automatic candidate. Batch advisory review writes `<source-stem>_race_vision_review.csv` with the model's verdict, a possible before/after bracket, and its reason. It can misidentify a crossing or overlook one, and it does not search for crossings the automatic scan missed. It **never exports clips**. Check the original footage at frame cadence, record only confirmed crossings in a separate CSV with a `video_seconds` column, then run `--crossings-csv` without `--lm-studio-model`. A three-lap clip needs four confirmed consecutive crossings.

## Distribute the project

Share the project source or ZIP these files: `README.md`, `race-data-flow.svg`, `Setup-RaceExtractor.ps1`, `requirements.txt`, `race_reviewer.py`, `race_extractor.py`, `vision_review.py`, and optionally `test_race_reviewer.py` and `test_race_extractor.py`. Do not copy `.venv` or distribute personal footage or logs. Recipients follow the same setup instructions. For an offline Windows x64/Python 3.11 install, download the Python installer on a connected machine and prepare wheels in the project folder using:

```powershell
& .\.venv\Scripts\python.exe -m pip download --only-binary=:all: -r .\requirements.txt -d .\wheelhouse
```

Transfer the installer and `wheelhouse` with the project. Install Python, then run `.\Setup-RaceExtractor.ps1 -Wheelhouse .\wheelhouse`.

Run automated checks with `& .\.venv\Scripts\python.exe -m unittest -v`.

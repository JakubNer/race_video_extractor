# Race Video Extractor

Find the fastest **up to five continuous runs of N consecutive laps** in a single recording. Runs may overlap. The extractor uses a local Tesseract OCR model to read the HUD clock and OpenCV to match the approach to the start/finish line. FFmpeg renders review clips with source audio (if present). It runs offline after setup, without a GPU, LM Studio, an LLM, or a remote API.

## Setup on Windows

1. Install [Python 3.11 x64](https://www.python.org/downloads/windows/). Enable **Add Python to PATH** or pass its full executable path as `-PythonCommand` below.
2. In PowerShell, open this project folder and run:

   ```powershell
   .\Setup-RaceExtractor.ps1 -InstallTesseract
   ```

   This uses Windows Package Manager to install [UB Mannheim's Tesseract 5](https://github.com/UB-Mannheim/tesseract/wiki) with its standard English OCR data. If you don't have `winget`, download and install Tesseract from that link, include English (`eng.traineddata`), then run ` .\Setup-RaceExtractor.ps1` without the switch. The extractor checks `PATH` and `C:\Program Files\Tesseract-OCR`; for a nonstandard install, set `$env:TESSERACT_CMD = 'C:\path\to\tesseract.exe'`. If PowerShell blocks the setup script, use `powershell -NoProfile -ExecutionPolicy Bypass -File .\Setup-RaceExtractor.ps1` (append `-InstallTesseract` if needed).
3. The setup script installs pinned [NumPy](https://pypi.org/project/numpy/), [OpenCV](https://pypi.org/project/opencv-python/), and [imageio-ffmpeg](https://pypi.org/project/imageio-ffmpeg/) into `.venv` from PyPI. The last package supplies FFmpeg; no separate FFmpeg install is needed on Windows x64. Labels use Windows' Arial font.

## Run it

```powershell
$folder = 'C:\Users\jakub\Videos\Radeon ReLive\Star Citizen'
$video = Join-Path $folder 'Star Citizen_2026.11.27-06.54.mp4'
$reference = Join-Path $folder 'time_reference.png'
& .\.venv\Scripts\python.exe .\race_extractor.py $video $reference '14:55:07' '14:56:07' 1
```

The five required inputs, in order:

1. Original video file (constant-frame-rate MP4 recommended).
2. JPG or PNG screenshot with a solid red arrow pointing toward the clock, without covering its digits. A full-frame screenshot from the recording is best. Cropped or resized screenshots can also work if nearby static HUD text can be matched.
3. On-screen `HH:MM:SS` when the ship crosses the start line.
4. On-screen `HH:MM:SS` when it next crosses that same line. Pick consecutive crossings in the same direction.
5. Number of **consecutive** laps in each clip. Change `1` to `2` to rank two-lap runs, for example.

Output goes next to the source. Example: `Star Citizen_2026.11.27-06.54_race_top01_1lap_00m59.641s.mp4`. A top-centered `Start` label appears for three seconds at the start of each lap (or until the next boundary for sub-three-second laps). The final crossing shows `End  MM:SS.mmm` for three seconds. After the finish, the script uses remaining footage when available and holds the last frame if the source ends. That review time is not part of the lap total. Exact matching output names are replaced on reruns; differently named older results remain. The original is not overwritten.

## Review and tune detection

The script learns about 2.5 seconds of approach footage from each reference, looks for similar sequences at several speeds, then refines candidate crossings at frame cadence. It writes `<source-stem>_race_crossings.csv` with video offsets and match scores. Those scores are similarities, not probabilities. Times are displayed with milliseconds, but are limited by the video frame rate and the accuracy of the crossing detection. An on-screen clock only identifies a second; the first readable frame of that second is an approximation, not a guarantee of the exact crossing. Edited footage, moving or hidden HUDs, variable frame rate, a different racing line, and similar scenery elsewhere can all affect results.

- `--scan-only`: write and review the CSV without rendering.
- `--clock-roi 1847,95,46,14`: manually select clock pixels as `X,Y,W,H` (example for the supplied 1920×1080 source).
- `--video-times`: interpret inputs 3 and 4 as elapsed video seconds or `HH:MM:SS.mmm` instead of using OCR. Keep the screenshot argument as a placeholder. Use this to supply frame-checked references.
- `--scene-roi X,Y,W,H`: constrain matching to the part of the frame showing a distinctive landmark rather than the cockpit or HUD.
- `--threshold 0.65`: raise the default (`0.57`) for false positives or lower it for missed crossings. `--approach 3` changes the approach duration in seconds.
- `--min-lap 45 --max-lap 80`: bound plausible single-lap durations. Automatic mode defaults to 55–160% of the reference lap duration. Set the minimum below the fastest plausible lap; the detector also uses it to suppress duplicate matches.

For final results, copy the automatic CSV to `reviewed.csv`, then add, remove, or fix rows in the `video_seconds` column after checking the source footage. For example, remove a candidate at the end of a recording if the ship never actually crossed. Export without rescanning:

```powershell
& .\.venv\Scripts\python.exe .\race_extractor.py $video $reference '14:55:07' '14:56:07' 2 --crossings-csv .\reviewed.csv
```

Reviewed mode uses the supplied crossings directly and only applies lap bounds if specified. Review is important: if a crossing is missed, a long interval between matches can otherwise be mistaken for one lap. The extractor exports fewer than five rather than duplicating runs.

## Distribute the project

Share the project source or ZIP these files: `README.md`, `Setup-RaceExtractor.ps1`, `requirements.txt`, `race_extractor.py`, `clock_ocr.py`, and optionally `test_race_extractor.py`. Do not copy `.venv` or distribute personal footage or logs. Recipients follow the same setup instructions. For an offline Windows x64/Python 3.11 install, download the Python and Tesseract installers on a connected machine and prepare wheels in the project folder using:

```powershell
& .\.venv\Scripts\python.exe -m pip download --only-binary=:all: -r .\requirements.txt -d .\wheelhouse
```

Transfer the installers and `wheelhouse` with the project. Install Python and Tesseract from those installers, then run `.\Setup-RaceExtractor.ps1 -Wheelhouse .\wheelhouse`. Do not use `-InstallTesseract` offline.

Run automated checks with `& .\.venv\Scripts\python.exe -m unittest -v`.

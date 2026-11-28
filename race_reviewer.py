"""Verify race crossings interactively, then optionally export clips."""

import argparse
import os
from pathlib import Path
import subprocess
import sys
import tempfile

import cv2 as cv

from clock_ocr import DAY, ClockMapper, clock_seconds, clock_text, tesseract_path
from race_extractor import Video, detect, elapsed, export_runs, report, video_seconds
from vision_review import ask_lm_studio, parse_review, review_frames


def choose_recording():
    from tkinter import Tk, filedialog

    root = Tk()
    root.withdraw()
    try:
        root.attributes('-topmost', True)
        selected = filedialog.askopenfilename(parent=root, title='Choose the original race recording',
                                              filetypes=[('Video', '*.mp4 *.mkv *.mov *.avi *.webm'),
                                                         ('All files', '*.*')])
        return Path(selected) if selected else None
    finally:
        root.destroy()


def open_recording(path):
    if not hasattr(os, 'startfile'):
        print('Opening the default player is supported on Windows only.')
        return
    try:
        os.startfile(str(path))
    except OSError as error:
        print(f'Could not open the default player: {error}')


def yes(prompt):
    return input(f'{prompt} [y/N] ').strip().lower() in ('y', 'yes')


def choose_clock_area(video):
    while True:
        text = input('Frame for clock selection: Enter for the midpoint, or enter a video position (HH:MM:SS): ').strip()
        try:
            position = video_seconds(text) if text else video.duration/2
            if not 0 <= position < video.duration:
                raise ValueError('Choose a position within the recording.')
            break
        except ValueError as error:
            print(error)
    image = video.frame(position)
    height, width = image.shape[:2]
    scale = min(1., 1120/width, 650/height)
    preview = cv.resize(image, (round(width*scale), round(height*scale)), interpolation=cv.INTER_AREA)
    ph, pw = preview.shape[:2]
    window = 'Draw a box around the clock digits, then press Enter'
    print('Select only the clock digits in the preview. Press Enter to accept or C to cancel.', flush=True)
    try:
        x, y, w, h = cv.selectROI(window, preview, showCrosshair=False)
    finally:
        cv.destroyWindow(window)
    if not w or not h:
        return None
    left, right = round(x*width/pw), round((x+w)*width/pw)
    top, bottom = round(y*height/ph), round((y+h)*height/ph)
    return left, top, right-left, bottom-top


def gate_examples(mapper):
    print('Enter crossings in playback order. Use the same gate and direction for each example.')
    print('The first two must be consecutive passes. The clock identifies a second, not the exact crossing frame.')
    print('Add more examples if available. Enter one clock time at a time or a comma-separated list.')
    refs = []
    while True:
        text = input(f'Gate crossing {len(refs)+1} (on-screen HH:MM:SS, blank when done): ').strip()
        if not text:
            if len(refs) >= 2:
                return refs
            print('At least two crossings are required.')
            continue
        try:
            batch = [mapper.locate(clock_seconds(label.strip())) for label in text.split(',')]
            combined = refs + batch
            if any(a >= b for a, b in zip(combined, combined[1:])):
                raise ValueError('Use distinct crossings in playback order, even when the clock passes midnight.')
            refs = combined
        except ValueError as error:
            print(error)


def locate_crossing(mapper, video, label):
    return video.frame_timestamp(mapper.locate(clock_seconds(label)))


def model_adjustment(video, timestamp, references, default_model):
    model = input(f'Local LM Studio vision model [{default_model}]: ').strip() or default_model
    print('Asking the local vision model about this crossing...', flush=True)
    try:
        image, times = review_frames(video, timestamp, references[:2])
        verdict, before, after, reason = parse_review(ask_lm_studio(model, image, 1234), times)
    except (ValueError, OSError, cv.error) as error:
        print(f'Qwen review unavailable: {error}. Continue with manual review.')
        return None
    print(f'Qwen: {verdict}. {reason}')
    if after:
        print(f'Proposed crossing: video {elapsed(float(after))} (bracket starts at {elapsed(float(before))}).')
        if yes('Use this proposed crossing?'):
            return float(after)
    return None


def verify_candidates(path, video, mapper, refs, candidates, default_model):
    accepted = set()
    for index, (timestamp, _, source) in enumerate(sorted(candidates), 1):
        while True:
            clock = clock_text(int(timestamp)+mapper.offset)
            print(f'\n{index}/{len(candidates)}: clock ~{clock}, video {elapsed(timestamp)} ({source})')
            action = input('[k]eep / [r]eject / [c]orrect clock time / [o]pen video / [q]wen / e[x]it: ').strip().lower()
            if action == 'r':
                break
            if action == 'x':
                return None
            if action == 'o':
                open_recording(path)
            elif action == 'c':
                label = input('Corrected on-screen HH:MM:SS (blank to go back): ').strip()
                if label:
                    try:
                        timestamp = locate_crossing(mapper, video, label)
                    except ValueError as error:
                        print(error)
            elif action == 'q':
                proposed = model_adjustment(video, timestamp, refs, default_model)
                if proposed is not None and 0 <= proposed < video.duration:
                    timestamp = proposed
            elif action == 'k':
                if not 0 <= timestamp < video.duration:
                    print('This crossing is outside the recording. Correct or reject it.')
                elif round(timestamp, 6) in accepted:
                    print('You already kept this crossing. Correct or reject the duplicate.')
                else:
                    accepted.add(round(timestamp, 6))
                    break
    while True:
        label = input('Add a missed crossing by on-screen HH:MM:SS, [o]pen video, or Enter to finish: ').strip()
        if not label:
            return sorted(accepted)
        if label.lower() == 'o':
            open_recording(path)
            continue
        try:
            timestamp = round(locate_crossing(mapper, video, label), 6)
            if not 0 <= timestamp < video.duration or timestamp in accepted:
                raise ValueError('Use a new crossing within the recording.')
            accepted.add(timestamp)
        except ValueError as error:
            print(error)


def review(path, default_model):
    path = path.resolve(strict=True)
    if yes('Open the original recording in the default video player?'):
        open_recording(path)
    video = Video(path)
    try:
        if video.duration >= DAY:
            raise ValueError('Use a recording shorter than 24 hours to identify each clock time unambiguously.')
        exe = tesseract_path()
        while True:
            roi = choose_clock_area(video)
            if roi is None:
                return
            print('Reading the on-screen clock...', flush=True)
            try:
                mapper = ClockMapper(exe, video, roi)
                break
            except ValueError as error:
                print(error)
                if not yes('Try another clock area?'):
                    return
        refs = gate_examples(mapper)
        print(f'Scanning with {len(refs)} gate examples...', flush=True)
        candidates = detect(video, refs, None, .55*(refs[1]-refs[0]), .57, 2.5)
        accepted = verify_candidates(path, video, mapper, refs, candidates, default_model)
    finally:
        video.close()
    if accepted is None:
        return
    if len(accepted) < 2:
        print('At least two confirmed crossings are needed. Nothing saved or exported.')
        return
    print('\nFinal crossings in playback order:')
    for timestamp in accepted:
        print(f'  Clock ~{clock_text(int(timestamp)+mapper.offset)}  |  Video {elapsed(timestamp)}')
    output = path.with_name(f'{path.stem}_race_reviewed_crossings.csv')
    if not yes(f'Save {len(accepted)} crossings to {output.name}' + (' (replace existing file)?' if output.exists() else '?')):
        return
    crossings = [(timestamp, 1., 'reviewed') for timestamp in accepted]
    with tempfile.TemporaryDirectory(prefix='.race-', dir=path.parent) as temp:
        staged = Path(temp) / 'reviewed.csv'
        report(staged, crossings)
        staged.replace(output)
    print(f'Saved reviewed crossings: {output}')
    if not yes('Export the fastest runs now?'):
        return
    while True:
        value = input(f'Consecutive laps per clip (1–{len(crossings)-1}, Enter to skip): ').strip()
        if not value:
            return
        try:
            laps = int(value)
        except ValueError:
            laps = 0
        if 1 <= laps < len(crossings):
            export_runs(path, crossings, laps)
            return
        print('Choose a lap count that fits the confirmed crossings.')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('video', nargs='?', type=Path, help='optional original recording; otherwise show a file picker')
    parser.add_argument('--model', default='race-vision', help='default local LM Studio vision model (prompt can override)')
    args = parser.parse_args()
    try:
        path = args.video or choose_recording()
        if path is not None:
            review(path, args.model)
        return 0
    except (KeyboardInterrupt, EOFError):
        print('\nReview ended.')
        return 130
    except (ValueError, OSError, subprocess.SubprocessError, cv.error) as error:
        print(f'Error: {error}', file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main())

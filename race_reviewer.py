"""Verify race crossings interactively, then optionally export clips."""

import argparse
import os
from pathlib import Path
import subprocess
import sys
import tempfile

import cv2 as cv

from race_extractor import Video, detect, export_runs, report, video_elapsed, video_seconds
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


def yes(prompt, *, default=False):
    choices = '[Y/n]' if default else '[y/N]'
    answer = input(f'{prompt} {choices} ').strip().lower()
    return answer in ('y', 'yes') if answer else default


TIME_INPUT = 'elapsed time from the video playback controls, HH:MM:SS'


def crossing_position(video, label):
    position = video_seconds(label)
    if not 0 <= position < video.duration:
        raise ValueError('Enter a player timeline position within the recording.')
    return position


def gate_examples(video):
    print('Enter crossings in playback order. Use the same gate and direction for each example.')
    print('The first two must be consecutive passes.')
    print('Pause at each crossing. Read the elapsed time from the video playback controls.')
    print('Do not use the ServerTime overlay, total duration, or remaining time.')
    print('Add more examples if available. Enter one time at a time or a comma-separated list.')
    refs = []
    while True:
        text = input(f'Gate crossing {len(refs)+1} ({TIME_INPUT}; blank when done): ').strip()
        if not text:
            if len(refs) >= 2:
                return refs
            print('At least two crossings are required.')
            continue
        try:
            labels = text.removesuffix(',').split(',')
            batch = [crossing_position(video, label.strip()) for label in labels]
            combined = refs + batch
            if any(a >= b for a, b in zip(combined, combined[1:])):
                raise ValueError('Use distinct crossings in playback order.')
            refs = combined
        except ValueError as error:
            print(error)


def locate_crossing(video, label):
    return video.frame_timestamp(crossing_position(video, label))


def vision_first_pass(video, candidates, references, model, port):
    advice = {}
    for index, (timestamp, _, _) in enumerate(candidates, 1):
        print(f'Vision review {index}/{len(candidates)}: {video_elapsed(timestamp)}', flush=True)
        try:
            image, times = review_frames(video, timestamp, references[:2])
            advice[index] = parse_review(ask_lm_studio(model, image, port), times)
        except (ValueError, OSError, cv.error) as error:
            print(f'Vision review stopped: {error}. Continue with manual review.')
            break
    return advice


def vision_summary(result):
    verdict, before, after, reason = result
    summary = f'{verdict}: {reason}'
    if after:
        summary += f' Suggested time: {video_elapsed(float(after))} (after {video_elapsed(float(before))}).'
    return summary


def list_crossings(current, accepted):
    print('\nCurrent crossings in playback order:')
    rows = list(current.values())
    listed = {round(ts, 6) for ts, _, status in rows if status == 'kept'}
    rows.extend((ts, 'added', 'kept') for ts in accepted - listed)
    for timestamp, source, status in sorted(rows):
        print(f'  {video_elapsed(timestamp)} ({source}, {status})')


def verify_candidates(path, video, candidates, advice):
    if candidates:
        print('\nCrossing candidates in playback order:')
        for index, (timestamp, _, source) in enumerate(candidates, 1):
            summary = vision_summary(advice[index]) if index in advice else 'no vision advice'
            print(f'  {index}. {video_elapsed(timestamp)} ({source}) — {summary}')
    accepted = set()
    current = {index: (ts, source, 'pending') for index, (ts, _, source) in enumerate(candidates, 1)}
    for index, (timestamp, _, source) in enumerate(candidates, 1):
        result = advice.get(index)
        proposed = float(result[2]) if result and result[2] else None
        has_suggestion = proposed is not None and 0 <= proposed < video.duration
        suggestion = ' / use [s]uggested time' if has_suggestion else ''
        while True:
            print(f'\n{index}/{len(candidates)}: Video {video_elapsed(timestamp)} ({source})')
            if result:
                print(f'Vision advice: {vision_summary(result)}')
            current[index] = (timestamp, source, 'pending')
            action = input(f'[k]eep / [r]eject / [c]orrect time / [l]ist / [o]pen video{suggestion} / e[x]it: ').strip().lower()
            if action == 'l':
                list_crossings(current, accepted)
            elif action == 'r':
                current[index] = (timestamp, source, 'rejected')
                break
            elif action == 'x':
                return None
            elif action == 'o':
                open_recording(path)
            elif action == 'c':
                label = input(f'Corrected time ({TIME_INPUT}; blank to go back): ').strip()
                if label:
                    try:
                        timestamp = locate_crossing(video, label)
                    except ValueError as error:
                        print(error)
            elif action == 's' and has_suggestion:
                timestamp = proposed
            elif action == 'k':
                if not 0 <= timestamp < video.duration:
                    print('This crossing is outside the recording. Correct or reject it.')
                elif round(timestamp, 6) in accepted:
                    print('You already kept this crossing. Correct or reject the duplicate.')
                else:
                    accepted.add(round(timestamp, 6))
                    current[index] = (timestamp, source, 'kept')
                    break
    while True:
        label = input(f'Add a missed crossing ({TIME_INPUT}), [l]ist, [o]pen video, or Enter to finish: ').strip()
        if not label:
            return sorted(accepted)
        if label.lower() == 'l':
            list_crossings(current, accepted)
            continue
        if label.lower() == 'o':
            open_recording(path)
            continue
        try:
            timestamp = round(locate_crossing(video, label), 6)
            if not 0 <= timestamp < video.duration or timestamp in accepted:
                raise ValueError('Use a new crossing within the recording.')
            accepted.add(timestamp)
        except ValueError as error:
            print(error)


def review(path, default_model, port=1234):
    path = path.resolve(strict=True)
    if yes('Open the original recording in the default video player?', default=True):
        open_recording(path)
    video = Video(path)
    try:
        refs = gate_examples(video)
        model = input(f'Local LM Studio vision model [{default_model}; n to skip]: ').strip() or default_model
        print(f'Scanning with {len(refs)} gate examples...', flush=True)
        candidates = sorted(detect(video, refs, None, .55*(refs[1]-refs[0]), .57, 2.5))
        advice = {} if model.lower() == 'n' else vision_first_pass(video, candidates, refs, model, port)
        accepted = verify_candidates(path, video, candidates, advice)
    finally:
        video.close()
    if accepted is None:
        return
    if len(accepted) < 2:
        print('At least two confirmed crossings are needed. Nothing saved or exported.')
        return
    print('\nFinal crossings in playback order:')
    for timestamp in accepted:
        print(f'  Video {video_elapsed(timestamp)}')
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
    parser.add_argument('--lm-studio-port', type=int, default=os.environ.get('RACE_LM_STUDIO_PORT', '1234'),
                        help='local LM Studio port (default: RACE_LM_STUDIO_PORT or 1234)')
    args = parser.parse_args()
    if not 1 <= args.lm_studio_port <= 65535:
        parser.error('--lm-studio-port must be between 1 and 65535')
    try:
        path = args.video or choose_recording()
        if path is not None:
            review(path, args.model, args.lm_studio_port)
        return 0
    except (KeyboardInterrupt, EOFError):
        print('\nReview ended.')
        return 130
    except (ValueError, OSError, subprocess.SubprocessError, cv.error) as error:
        print(f'Error: {error}', file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main())

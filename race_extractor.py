"""Find repeated start/finish crossings and export the fastest lap runs."""

import argparse
import csv
import math
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

import cv2 as cv
import imageio_ffmpeg
import numpy as np

from clock_ocr import calibrate, clock_seconds, inside, locate_clock, tesseract_path
from vision_review import review_crossings


class Video:
    def __init__(self, path):
        self.cap = cv.VideoCapture(str(path))
        self.fps = self.cap.get(cv.CAP_PROP_FPS)
        self.count = int(self.cap.get(cv.CAP_PROP_FRAME_COUNT))
        if not self.cap.isOpened() or not math.isfinite(self.fps) or self.fps <= 0 or self.count < 2:
            self.cap.release()
            raise ValueError('Cannot open a timed video stream.')
        self.duration = self.count / self.fps

    def seek_frame(self, seconds):
        index = max(0, min(self.count-1, round(seconds*self.fps)))
        self.cap.set(cv.CAP_PROP_POS_FRAMES, index)
        if not self.cap.grab():
            raise ValueError(f'Cannot decode frame at {seconds:.3f}s.')

    def frame(self, seconds):
        self.seek_frame(seconds)
        ok, image = self.cap.retrieve()
        if not ok:
            raise ValueError(f'Cannot decode frame at {seconds:.3f}s.')
        return image

    def frame_timestamp(self, seconds):
        """Return the presentation timestamp of the frame selected by the scan."""
        self.seek_frame(seconds)
        return self.cap.get(cv.CAP_PROP_POS_MSEC) / 1000

    def close(self):
        self.cap.release()


def elapsed(seconds):
    ms = round(seconds*1000)
    return f'{ms//60000:02d}:{ms//1000%60:02d}.{ms%1000:03d}'


def video_seconds(text):
    if re.fullmatch(r'\d+(?:\.\d+)?', text):
        return float(text)
    if not re.fullmatch(r'\d+:[0-5]\d:[0-5]\d(?:\.\d+)?', text):
        raise ValueError('Video offsets must be seconds or HH:MM:SS.mmm.')
    h, m, s = text.split(':')
    return 3600*int(h) + 60*int(m) + float(s)


def parse_roi(text):
    if not re.fullmatch(r'\d+,\d+,\d+,\d+', text):
        raise argparse.ArgumentTypeError('Expected X,Y,W,H in source pixels.')
    return tuple(map(int, text.split(',')))


def descriptor(image, roi):
    if roi:
        x, y, w, h = roi
        image = image[y:y+h, x:x+w]
    else:
        h, w = image.shape[:2]
        image = image[h//7:5*h//6, w//7:6*w//7]
    small = cv.resize(image, (64, 40), interpolation=cv.INTER_AREA).astype(np.float32)
    gray = cv.cvtColor(small, cv.COLOR_BGR2GRAY)
    contrast = gray - cv.GaussianBlur(gray, (0, 0), 2)
    # Color records landmarks, while local contrast suppresses uniform lighting changes.
    color = cv.resize(small, (24, 15), interpolation=cv.INTER_AREA).ravel()
    edge = contrast.ravel()
    color -= color.mean()
    edge -= edge.mean()
    return np.concatenate((.6*color/max(np.linalg.norm(color), 1.),
                           .8*edge/max(np.linalg.norm(edge), 1.)))


def match_sequence(features, times, templates, scales):
    """Score complete approaches, allowing the same approach at different speeds."""
    scores = np.full(len(times), -1., dtype=np.float32)
    for offsets, reference in templates:
        weights = np.exp(offsets / 4)
        similarity = features @ reference.T
        for scale in scales:
            targets = times[:, None] + offsets[None, :]*scale
            parts = [np.interp(targets[:, k], times, similarity[:, k], left=-1, right=-1)
                     for k in range(len(offsets))]
            combined = np.average(parts, axis=0, weights=weights)
            # A good approach alone is not enough if the crossing frame differs.
            combined = .75*combined + .25*parts[-1]
            scores = np.maximum(scores, combined)
    return scores


def select_peaks(times, scores, references, min_gap, threshold):
    crossings = [(float(ts), 1., 'reference') for ts in references]
    peaks = [i for i, value in enumerate(scores) if value >= threshold
             and (i == 0 or value > scores[i-1]) and (i == len(scores)-1 or value >= scores[i+1])]
    for i in sorted(peaks, key=lambda i: -scores[i]):
        ts = float(times[i])
        if all(abs(ts - earlier[0]) >= min_gap for earlier in crossings):
            crossings.append((ts, float(scores[i]), 'match'))
    return sorted(crossings)


def detect(video, references, roi, min_gap, threshold, approach):
    templates = []
    for ts in references:
        offsets = np.linspace(-min(approach, ts), 0, 6) if ts > 0.1 else np.array([0.])
        templates.append((offsets, np.array([descriptor(video.frame(ts+d), roi) for d in offsets])))
    stride = max(1, round(video.fps/8))
    video.cap.set(cv.CAP_PROP_POS_FRAMES, 0)
    features = []
    for index in range(video.count):
        if not video.cap.grab():
            raise ValueError(f'Video decoding stopped unexpectedly at frame {index}.')
        if index % stride == 0:
            ok, frame = video.cap.retrieve()
            if not ok:
                raise ValueError(f'Cannot decode scan frame {index}.')
            features.append(descriptor(frame, roi))
        if index and index % round(video.fps*60) == 0:
            print(f'  Scanned {elapsed(index/video.fps)} / {elapsed(video.duration)}', flush=True)
    times = np.arange(len(features))*stride/video.fps
    scales = (.70, .85, 1., 1.2, 1.45)
    scores = match_sequence(np.array(features), times, templates, scales)
    peaks = select_peaks(times, scores, references, min_gap, threshold)
    refined = []
    for t, score, source in peaks:
        if source == 'match':
            # Re-score at frame cadence, keeping the reference crossings fixed.
            step = stride/video.fps
            lo = max(0, round((t-approach*max(scales)-step)*video.fps))
            hi = min(video.count-1, round((t+step)*video.fps))
            fine_times = np.arange(lo, hi+1)/video.fps
            video.cap.set(cv.CAP_PROP_POS_FRAMES, lo)
            local = []
            for _ in fine_times:
                ok, frame = video.cap.read()
                if not ok:
                    break
                local.append(descriptor(frame, roi))
            fine_times = fine_times[:len(local)]
            indices = np.flatnonzero(abs(fine_times-t) <= step)
            if len(indices):
                fine_scores = match_sequence(np.array(local), fine_times, templates, scales)
                winner = indices[np.argmax(fine_scores[indices])]
                t, score = float(fine_times[winner]), float(fine_scores[winner])
        refined.append((video.frame_timestamp(t), score, source))
    return sorted(refined)


def rank_runs(crossings, laps, min_gap, max_gap):
    times = [crossing[0] for crossing in crossings]
    runs = []
    for i in range(len(times)-laps):
        boundaries = times[i:i+laps+1]
        if all(min_gap <= b-a <= max_gap for a, b in zip(boundaries, boundaries[1:])):
            runs.append(boundaries)
    return sorted(runs, key=lambda run: (run[-1]-run[0], run[0]))[:5]


LABEL_SECONDS = 3


def crossing_labels(boundaries):
    """Label crossings without truncating labels when two fall within three seconds."""
    start = boundaries[0]
    available_at = []
    for index, crossing in enumerate(boundaries):
        if index == 0:
            text = 'Start'
        elif index == len(boundaries)-1:
            text = f'End  {elapsed(crossing-start)}'
        else:
            text = f'Lap  {elapsed(crossing-boundaries[index-1])}'
        slot = next((i for i, ready in enumerate(available_at) if ready <= crossing), len(available_at))
        until = crossing+LABEL_SECONDS
        if slot == len(available_at):
            available_at.append(until)
        else:
            available_at[slot] = until
        yield crossing, until, slot, text


def ffmpeg_export(video, boundaries, output):
    clip_start = max(0., boundaries[0]-LABEL_SECONDS)
    length = boundaries[-1]+LABEL_SECONDS-clip_start
    # Seek to a whole second so subtracting the seek offset cannot round a
    # source video timestamp to a different input-stream timebase tick.
    seek = math.floor(clip_start)
    font = Path(os.environ.get('WINDIR', r'C:\Windows')) / 'Fonts/arial.ttf'
    if not font.is_file():
        font = Path('/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf')
    if not font.is_file():
        raise ValueError('Video labels require Arial (Windows) or DejaVu Sans (Linux).')
    style = (f'fontfile={font.name}:x=(w-tw)/2:fontsize=h/19:'
             'fontcolor=white:box=1:boxcolor=black@0.70:boxborderw=12:expansion=none')
    with tempfile.TemporaryDirectory(prefix='.race-', dir=output.parent) as temp:
        folder = Path(temp)
        staged = folder/'clip.mp4'
        shutil.copyfile(font, folder/font.name)
        filters = [f'tpad=stop_mode=clone:stop_duration={LABEL_SECONDS}']
        for i, (crossing, until, slot, text) in enumerate(crossing_labels(boundaries)):
            filename = f'label{i}.txt'
            (folder/filename).write_text(text, encoding='utf-8')
            # Tolerate microsecond rounding when reading crossing CSVs.
            lo, hi = crossing-seek-1e-6, until-seek-1e-6
            filters.append(f"drawtext={style}:y=h*0.04+{slot}*(h/12+14):textfile={filename}:"
                           f"enable='gte(t,{lo:.6f})*lt(t,{hi:.6f})'")
        filters.append('pad=ceil(iw/2)*2:ceil(ih/2)*2')
        command = [imageio_ffmpeg.get_ffmpeg_exe(), '-hide_banner', '-loglevel', 'error', '-nostdin',
                   '-y', '-ss', str(seek), '-i', str(video), '-map', '0:v:0', '-map', '0:a:0?',
                   '-vf', ','.join(filters), '-af', 'apad', '-ss', f'{clip_start-seek:.6f}',
                   '-t', f'{length:.6f}', '-fps_mode', 'passthrough', '-enc_time_base:v', 'filter',
                   '-c:v', 'libx264', '-preset', 'fast', '-crf', '20', '-pix_fmt', 'yuv420p',
                   '-c:a', 'aac', '-b:a', '192k', '-movflags', '+faststart']
        subprocess.run([*command, str(staged)], cwd=folder, check=True)
        staged.replace(output)


def report(path, crossings):
    with path.open('w', encoding='utf-8', newline='') as file:
        writer = csv.writer(file)
        writer.writerow(('video_seconds', 'video_mm_ss_ms', 'match_score', 'source'))
        for t, score, source in crossings:
            writer.writerow((f'{t:.6f}', elapsed(t), f'{score:.3f}' if source == 'match' else '', source))


def reviewed_crossings(path):
    with path.open(encoding='utf-8-sig', newline='') as file:
        rows = csv.DictReader(file)
        if not rows.fieldnames or 'video_seconds' not in rows.fieldnames:
            raise ValueError('Reviewed CSV requires a video_seconds column.')
        return sorted((float(row['video_seconds']), 1., 'reviewed') for row in rows)


def export_runs(path, crossings, laps, min_gap=0., max_gap=math.inf, *, scan_only=False):
    validate_gaps(min_gap, max_gap)
    runs = rank_runs(crossings, laps, min_gap, max_gap)
    if not scan_only:
        for rank, run in enumerate(runs, 1):
            time = elapsed(run[-1]-run[0])
            output = path.with_name(f'{path.stem}_race_top{rank:02d}_{laps}lap_{time.replace(":", "m")}s.mp4')
            print(f'Exporting #{rank}: {time} -> {output.name}', flush=True)
            ffmpeg_export(path, run, output)
    print(f'{len(runs)} qualifying {laps}-lap run(s)' + ('; fewer than five.' if len(runs) < 5 else '.'))


def run(args):
    path = args.video.resolve(strict=True)
    video = Video(path)
    summary = path.with_name(f'{path.stem}_race_crossings.csv')
    try:
        if args.laps < 1 or not 0 < args.threshold <= 1 or not 0 < args.approach <= 10:
            raise ValueError('Use at least one lap, a threshold in (0,1], and an approach in (0,10] seconds.')
        if args.crossings_csv:
            crossings = reviewed_crossings(args.crossings_csv)
            if len(crossings) < 2 or any(not 0 <= c[0] < video.duration for c in crossings):
                raise ValueError('Reviewed CSV needs at least two crossings within the recording.')
            if len({row[0] for row in crossings}) != len(crossings):
                raise ValueError('Reviewed crossings must be distinct.')
            min_gap = args.min_lap if args.min_lap is not None else 0.
            max_gap = args.max_lap if args.max_lap is not None else math.inf
        else:
            frame = video.frame(0)
            if args.scene_roi and not inside(args.scene_roi, frame):
                raise ValueError('--scene-roi is outside the source frame.')
            if args.video_times:
                refs = [video_seconds(ts) for ts in (args.start, args.end)]
            else:
                exe = tesseract_path()
                targets = [clock_seconds(ts) for ts in (args.start, args.end)]
                roi = args.clock_roi
                if not roi:
                    image = cv.imdecode(np.fromfile(args.reference, dtype=np.uint8), cv.IMREAD_COLOR)
                    if image is None:
                        raise ValueError('Cannot read the annotated reference image.')
                    print('Locating clock near the arrow...', flush=True)
                    roi = locate_clock(exe, image, [frame, video.frame(video.duration*.5)])
                if not inside(roi, frame):
                    raise ValueError('--clock-roi is outside the source frame.')
                print(f'Reading clock in source ROI {roi}...', flush=True)
                refs = calibrate(exe, video, roi, targets)
            refs = [round(ts*video.fps)/video.fps for ts in refs]
            if not 0 <= refs[0] < refs[1] <= (video.count-1)/video.fps:
                raise ValueError('Start and end references must be in order and inside the source video.')
            sample_lap = refs[1] - refs[0]
            min_gap = args.min_lap if args.min_lap is not None else .55*sample_lap
            max_gap = args.max_lap if args.max_lap is not None else 1.6*sample_lap
            validate_gaps(min_gap, max_gap)
            print(f'References: {elapsed(refs[0])} and {elapsed(refs[1])}. Scanning approaches...', flush=True)
            crossings = detect(video, refs, args.scene_roi, min_gap, args.threshold, args.approach)
            report(summary, crossings)
            print(f'Found {len(crossings)} crossing candidates; review: {summary}', flush=True)
            if args.lm_studio_model:
                review = path.with_name(f'{path.stem}_race_vision_review.csv')
                review_crossings(video, crossings, refs, review, args.lm_studio_model, args.lm_studio_port)
                print(f'Advisory review: {review}. No clips exported; confirm crossings before export.')
                return 0
        export_runs(path, crossings, args.laps, min_gap, max_gap, scan_only=args.scan_only)
        return 0
    finally:
        video.close()


def validate_gaps(min_gap, max_gap):
    if not math.isfinite(min_gap) or not 0 <= min_gap < max_gap:
        raise ValueError('Lap bounds must be nonnegative and strictly increasing.')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('video', type=Path, help='source recording')
    parser.add_argument('reference', type=Path, help='JPG or PNG with a red arrow pointing at the clock')
    parser.add_argument('start', help='on-screen HH:MM:SS at the first sample crossing')
    parser.add_argument('end', help='on-screen HH:MM:SS at the next crossing')
    parser.add_argument('laps', type=int, help='consecutive laps per output clip')
    parser.add_argument('--video-times', action='store_true', help='interpret start/end as elapsed offsets instead of on-screen clock')
    parser.add_argument('--clock-roi', type=parse_roi, help='override clock rectangle X,Y,W,H')
    parser.add_argument('--scene-roi', type=parse_roi, help='match only this course rectangle X,Y,W,H')
    parser.add_argument('--threshold', type=float, default=.57, help='minimum visual similarity (default: .57)')
    parser.add_argument('--approach', type=float, default=2.5, help='approach template length (default: 2.5 seconds)')
    parser.add_argument('--min-lap', type=float, help='minimum plausible single lap duration in seconds')
    parser.add_argument('--max-lap', type=float, help='maximum plausible single lap duration in seconds')
    parser.add_argument('--scan-only', action='store_true', help='scan/report without rendering')
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--crossings-csv', type=Path, help='use manually reviewed video_seconds instead of detection')
    mode.add_argument('--lm-studio-model', help='review candidates with this local vision model; never export clips')
    parser.add_argument('--lm-studio-port', type=int, default=1234, help='local LM Studio server port (default: 1234)')
    args = parser.parse_args()
    if not 1 <= args.lm_studio_port <= 65535:
        parser.error('--lm-studio-port must be between 1 and 65535')
    try:
        return run(args)
    except (ValueError, OSError, subprocess.SubprocessError, cv.error) as error:
        print(f'Error: {error}', file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main())

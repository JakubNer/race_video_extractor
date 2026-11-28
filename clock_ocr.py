"""Local OCR and clock-to-video calibration."""

import csv
import io
import os
from pathlib import Path
import re
import shutil
import subprocess
from collections import Counter
from concurrent.futures import ThreadPoolExecutor

import cv2 as cv
import numpy as np

DAY = 86400
CLOCK = re.compile(r"(?<!\d)([01]?\d|2[0-3]):([0-5]\d):([0-5]\d)(?!\d)")


def clock_seconds(text):
    match = CLOCK.fullmatch(text)
    if not match:
        raise ValueError(f"Expected a 24-hour on-screen clock (HH:MM:SS), got {text!r}")
    h, m, s = map(int, match.groups())
    return 3600 * h + 60 * m + s


def tesseract_path():
    exe = os.environ.get('TESSERACT_CMD') or shutil.which('tesseract')
    if not exe and os.name == 'nt':
        candidate = Path(os.environ.get('ProgramFiles', r'C:\Program Files')) / 'Tesseract-OCR/tesseract.exe'
        if candidate.is_file():
            exe = str(candidate)
    if not exe:
        raise ValueError('Tesseract not found; install it or set TESSERACT_CMD.')
    return exe


def ocr(exe, image, *args):
    encoded = cv.imencode('.png', image)[1].tobytes()
    result = subprocess.run([exe, 'stdin', 'stdout', '--dpi', '200', *args],
                            input=encoded, capture_output=True, check=True, timeout=30)
    return result.stdout.decode('utf-8', errors='replace')


def arrow_tip(image):
    b, g, r = cv.split(image.astype(np.int16))
    red = ((r > 155) & (r - g > 80) & (r - b > 80)).astype(np.uint8)
    _, labels, stats, _ = cv.connectedComponentsWithStats(red)
    if len(stats) == 1:
        raise ValueError('No red arrow found in the reference image.')
    group = int(np.argmax(stats[1:, cv.CC_STAT_AREA])) + 1
    ys, xs = np.where(labels == group)
    points = np.column_stack((xs, ys)).astype(np.float32)
    if len(points) < 20:
        raise ValueError('Red arrow is too small to locate.')
    _, axes = cv.PCACompute(points, mean=None)
    projection = points @ axes[0]
    spread = np.ptp(projection)
    ends = [points[projection <= projection.min() + spread * .08],
            points[projection >= projection.max() - spread * .08]]
    head = max(ends, key=lambda end: np.ptp(end @ axes[1]))
    return head.mean(axis=0)


def locate_clock(exe, reference, frames):
    """Find the clock near the arrow, then register adjacent static HUD text."""
    tip_x, tip_y = arrow_tip(reference)
    h, w = reference.shape[:2]
    x0, y0 = max(0, int(tip_x - .22*w)), max(0, int(tip_y - .13*h))
    crop = reference[y0:min(h, int(tip_y + .13*h)), x0:min(w, int(tip_x + .55*w))]
    zoom = 3
    enlarged = cv.resize(crop, None, fx=zoom, fy=zoom, interpolation=cv.INTER_CUBIC)
    rows = list(csv.DictReader(io.StringIO(ocr(exe, enlarged, '--psm', '11', 'tsv')), delimiter='\t'))
    words = [row for row in rows if row.get('level') == '5' and row.get('text')]

    def box(row):
        x, y, width, height = (int(row[k]) / zoom for k in ('left', 'top', 'width', 'height'))
        return x0 + x, y0 + y, width, height

    clocks = [row for row in words if CLOCK.search(row['text'])]
    if not clocks:
        raise ValueError('No HH:MM:SS text read near the arrow. Use a clear screenshot or --clock-roi.')
    target = min(clocks, key=lambda row: abs(box(row)[1] + box(row)[3]/2 - tip_y)*4 + abs(box(row)[0] - tip_x))
    tx, ty, tw, th = box(target)
    anchors = [row for row in words if row is not target and
               abs(box(row)[1] - ty) < th*.6 and re.search(r'[A-Za-z]{5,}', row['text']) and
               box(row)[0] >= tip_x + 8]
    if anchors:
        # A distinctive static word (e.g. ServerTime) survives clock changes and cropped screenshots.
        anchor = max(anchors, key=lambda row: box(row)[2])
        ax, ay, aw, ah = box(anchor)
        ix, iy = max(0, round(ax)-2), max(0, round(ay)-2)
        template = cv.cvtColor(reference[iy:round(ay+ah)+2, ix:round(ax+aw)+2], cv.COLOR_BGR2GRAY)
        best = (-1, None)
        for frame in frames:
            gray = cv.cvtColor(frame, cv.COLOR_BGR2GRAY)
            guess = frame.shape[1] / w
            scales = sorted(set(np.r_[np.geomspace(.32, 2.5, 44), guess, frame.shape[0]/h]))
            for scale in scales:
                if template.shape[0]*scale < 5 or template.shape[1]*scale >= gray.shape[1]:
                    continue
                sample = cv.resize(template, None, fx=scale, fy=scale, interpolation=cv.INTER_AREA if scale < 1 else cv.INTER_LINEAR)
                _, score, _, (px, py) = cv.minMaxLoc(cv.matchTemplate(gray, sample, cv.TM_CCOEFF_NORMED))
                pad_x, pad_y = max(4, tw*.10*scale), max(4, th*.65*scale)
                roi = (round(px + (tx-ix)*scale-pad_x), round(py + (ty-iy)*scale-pad_y),
                       round(tw*scale+2*pad_x), round(th*scale+2*pad_y))
                if score > best[0] and inside(roi, frame):
                    best = (score, roi)
        if best[0] >= .52:
            return best[1]
    # Same framing, even if resized. The explicit override handles unregistered crops.
    fh, fw = frames[0].shape[:2]
    if abs((fw/fh)/(w/h)-1) < .025:
        return (max(0, round((tx-2)*fw/w)), max(0, round((ty-2)*fh/h)),
                round((tw+4)*fw/w), round((th+4)*fh/h))
    raise ValueError('Could not align the annotated screenshot to the video. Supply --clock-roi X,Y,W,H.')


def inside(roi, image):
    x, y, w, h = roi
    return min(x, y) >= 0 and min(w, h) > 0 and x+w <= image.shape[1] and y+h <= image.shape[0]


def read_clock(exe, image, roi):
    x, y, w, h = roi
    gray = cv.cvtColor(image[y:y+h, x:x+w], cv.COLOR_BGR2GRAY)
    zoom = max(2., 55/h)
    enlarged = cv.resize(gray, None, fx=zoom, fy=zoom, interpolation=cv.INTER_CUBIC)
    for variant in (enlarged, 255-cv.threshold(enlarged, 0, 255, cv.THRESH_BINARY | cv.THRESH_OTSU)[1]):
        text = ocr(exe, variant, '--psm', '7', '-c', 'tessedit_char_whitelist=0123456789:')
        match = CLOCK.search(text)
        if match:
            return clock_seconds(match[0])
    return None


def estimate_offset(readings):
    offsets = Counter((clock - int(timestamp)) % DAY for timestamp, clock in readings if clock is not None)
    if not offsets:
        return None
    center = max(offsets, key=lambda value: sum(offsets[(value + i) % DAY] for i in (-1, 0, 1)))
    supporting = sum(offsets[(center + i) % DAY] for i in (-1, 0, 1))
    if supporting < 3 or supporting <= sum(offsets.values()) / 2:
        return None
    return center


def clock_text(seconds):
    seconds %= DAY
    return f'{seconds//3600:02d}:{seconds//60%60:02d}:{seconds%60:02d}'


class ClockMapper:
    def __init__(self, exe, video, roi):
        self.exe, self.video, self.roi = exe, video, roi
        self.offset = estimate_offset(self.readings(np.linspace(0, max(0, video.duration-.25), 12)))
        if self.offset is None:
            raise ValueError('Could not calibrate the clock. Select only the clock digits on a clear frame.')

    def readings(self, times):
        pictures = [(ts, self.video.frame(ts)) for ts in times]
        with ThreadPoolExecutor(max_workers=4) as pool:
            clocks = pool.map(lambda pair: read_clock(self.exe, pair[1], self.roi), pictures)
            return [(pair[0], clock) for pair, clock in zip(pictures, clocks)]

    def locate(self, target):
        video = self.video
        center = (target-self.offset) % DAY
        if center >= DAY-3 and center >= video.duration+2:
            center -= DAY
        lo, hi = max(0, center-2), min(video.duration-1/video.fps, center+2)
        nearby = self.readings(np.arange(lo, hi+.001, .2)) if hi >= lo else []
        hits = [i for i, (_, clock) in enumerate(nearby) if clock == target]
        # Prefer a sustained reading, not a single OCR hallucination.
        consecutive = [i for i in hits if i+1 in hits]
        if not consecutive:
            raise ValueError(f'Could not confirm clock time {clock_text(target)}. Check the label and clock area.')
        index = consecutive[0]
        right = nearby[index][0]
        left = nearby[max(0, index-1)][0]
        # Refine to a source frame, keeping the first confirmed frame of that second.
        first, last = round(left*video.fps), round(right*video.fps)
        fine = self.readings(np.arange(first, last+1)/video.fps)
        return next((ts for ts, clock in fine if clock == target), right)


def calibrate(exe, video, roi, targets):
    mapper = ClockMapper(exe, video, roi)
    return [mapper.locate(target) for target in targets]

"""Optional, advisory crossing review using LM Studio on localhost."""

import base64
import csv
import json
import math
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

import cv2 as cv
import numpy as np


PROMPT = (
    'Review a first-person racing video for a physical start/finish crossing. '
    'The first row shows two course references (approximate, not proof). '
    'The numbered frames below are one chronological sequence, left to right then top to bottom. '
    'Find evidence the camera passed through the same gate or over the same line, '
    'not just that the gate appears or the approach looks similar. If the sequence ends '
    'before passage can be seen, do not answer crossed. Reply with only a JSON object: '
    '{"verdict":"crossed|not_crossed|uncertain","before":0,"after":1,"reason":"brief evidence"}. '
    'For crossed, before is a labelled frame definitely before passage and after is a '
    'labelled frame definitely at or after passage. Otherwise both must be null.'
)


def review_frames(video, candidate, references):
    """Build one contact sheet to avoid requiring multi-image API support."""
    start = max(0, math.floor((candidate-5)*video.fps))
    stop = min(video.count-1, math.ceil((candidate+5)*video.fps))
    indices = list(range(start, stop+1, max(1, round(video.fps/2))))
    if indices[-1] != stop:
        indices.append(stop)
    width, height, cols = 384, 240, 4
    sheet = np.zeros((height*(1+math.ceil(len(indices)/cols)), width*cols, 3), dtype=np.uint8)

    def tile(row, col, frame, label):
        h, w = frame.shape[:2]
        scale = min(width/w, (height-24)/h)
        thumb = cv.resize(frame, (max(1, round(w*scale)), max(1, round(h*scale))))
        y, x = row*height, col*width
        sheet[y:y+thumb.shape[0], x:x+thumb.shape[1]] = thumb
        cv.putText(sheet, label, (x+5, y+height-6), cv.FONT_HERSHEY_SIMPLEX, .55, (255, 255, 255), 1, cv.LINE_AA)

    for col, nominal in enumerate(references):
        tile(0, col, video.frame(nominal), f'Course reference {col+1}')
    times = []
    for frame_id, index in enumerate(indices):
        frame = video.frame(index/video.fps)
        times.append(video.cap.get(cv.CAP_PROP_POS_MSEC)/1000)
        tile(1+frame_id//cols, frame_id%cols, frame, f'Frame {frame_id:02d}  {times[-1]:.3f}s')
    ok, encoded = cv.imencode('.jpg', sheet, [cv.IMWRITE_JPEG_QUALITY, 88])
    if not ok:
        raise ValueError('Could not encode crossing review contact sheet.')
    return base64.b64encode(encoded).decode('ascii'), times


def ask_lm_studio(model, image, port):
    body = dict(model=model, temperature=0, max_output_tokens=256, store=False, input=[
        {'type': 'text', 'content': PROMPT},
        {'type': 'image', 'data_url': f'data:image/jpeg;base64,{image}'},
    ])

    def send(options):
        request = Request(f'http://127.0.0.1:{port}/api/v1/chat',
                          data=json.dumps(options).encode(), headers={'Content-Type': 'application/json'})
        with urlopen(request, timeout=180) as response:
            return json.load(response)

    try:
        try:
            payload = send(dict(body, reasoning='off'))
        except HTTPError as error:
            with error:
                details = error.read(8192).decode('utf-8', errors='replace')
            if error.code != 400 or 'reasoning' not in details.lower():
                raise ValueError(f'LM Studio returned HTTP {error.code}: {details}') from error
            # Some non-reasoning models reject the setting rather than ignoring it.
            payload = send(body)
    except (URLError, TimeoutError) as error:
        raise ValueError(f'LM Studio request failed: {error}. Check the server, loaded vision model and port.') from error
    try:
        return next((item['content'] for item in payload['output'] if item['type'] == 'message'), None)
    except (KeyError, TypeError) as error:
        raise ValueError('Unexpected response from LM Studio.') from error


def parse_review(content, times):
    invalid = ('uncertain', '', '', 'Invalid model response or frame IDs')
    if not isinstance(content, str):
        return invalid
    content = content.strip()
    if content.startswith('```') and content.endswith('```'):
        content = content.partition('\n')[2][:-3]
    try:
        result = json.loads(content)
        verdict, before, after, reason = (result[key] for key in ('verdict', 'before', 'after', 'reason'))
    except (ValueError, KeyError, TypeError):
        return invalid
    if not isinstance(reason, str):
        return invalid
    if verdict == 'crossed':
        if (type(before) is not int or type(after) is not int or
                not 0 <= before < after < len(times) or times[before] >= times[after]):
            return invalid
        return verdict, f'{times[before]:.6f}', f'{times[after]:.6f}', reason
    if verdict in ('not_crossed', 'uncertain') and before is None and after is None:
        return verdict, '', '', reason
    return invalid


def review_crossings(video, crossings, references, output, model, port):
    with output.open('w', encoding='utf-8', newline='') as file:
        writer = csv.writer(file)
        # Deliberately not a --crossings-csv input: a bracket is not a confirmed crossing.
        writer.writerow(('candidate_seconds', 'source', 'verdict', 'before_seconds', 'after_seconds', 'reason'))
        for candidate, _, source in crossings:
            print(f'  LM Studio reviewing candidate at {candidate:.3f}s...', flush=True)
            image, times = review_frames(video, candidate, references)
            verdict, before, after, reason = parse_review(ask_lm_studio(model, image, port), times)
            writer.writerow((f'{candidate:.6f}', source, verdict, before, after, reason))
            file.flush()

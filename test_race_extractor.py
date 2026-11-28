from argparse import Namespace
from contextlib import redirect_stderr
import csv
import io
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import Mock, patch

import cv2 as cv
import imageio_ffmpeg
import numpy as np

from clock_ocr import DAY, arrow_tip, clock_seconds, estimate_offset, ocr, tesseract_path
from race_extractor import Video, crossing_labels, detect, elapsed, ffmpeg_export, main, rank_runs, run, video_seconds
from vision_review import ask_lm_studio, parse_review


class RaceTests(unittest.TestCase):
    def test_rank_overlapping_windows_and_cap_at_five(self):
        crossings = [(t, 1, 'test') for t in (0, 9, 17, 27, 37, 47, 57, 67, 77)]
        result = rank_runs(crossings, 2, 6, 12)
        self.assertEqual(result, [[0, 9, 17], [9, 17, 27], [17, 27, 37], [27, 37, 47], [37, 47, 57]])
        self.assertEqual(rank_runs(crossings[:3], 2, 9, 12), [])

    def test_failed_second_render_preserves_destinations_and_stops(self):
        with tempfile.TemporaryDirectory() as temp:
            source = Path(temp) / 'race.mp4'
            source.write_bytes(b'source')
            csv_path = source.with_suffix('.csv')
            csv_path.write_text('video_seconds\n20\n4\n3\n8\n', encoding='utf-8')
            first, second, third = [source.with_name(f'race_race_top{i:02d}_1lap_00m{gap:02d}.000s.mp4')
                                    for i, gap in enumerate((1, 4, 12), 1)]
            second.write_bytes(b'previous clip')

            def ffmpeg(command, **kwargs):
                Path(command[-1]).write_bytes(b'new clip')
                if ffmpeg_mock.call_count == 2:
                    raise subprocess.CalledProcessError(1, command)

            cli = ['race_extractor.py', str(source), 'unused', 'unused', 'unused', '1', '--crossings-csv', str(csv_path)]
            with (patch('sys.argv', cli), patch('race_extractor.Video', return_value=Mock(duration=30.)),
                  patch('race_extractor.detect') as scan,
                  patch('race_extractor.subprocess.run', side_effect=ffmpeg) as ffmpeg_mock,
                  redirect_stderr(io.StringIO()) as errors):
                self.assertEqual(main(), 1)
            scan.assert_not_called()
            self.assertEqual(ffmpeg_mock.call_count, 2)
            self.assertIn('Error:', errors.getvalue())
            self.assertEqual(first.read_bytes(), b'new clip')
            self.assertEqual(second.read_bytes(), b'previous clip')
            self.assertFalse(third.exists())
            self.assertEqual(source.read_bytes(), b'source')

    def test_clocks_and_elapsed(self):
        self.assertEqual(clock_seconds('14:55:07'), 53707)
        with self.assertRaises(ValueError):
            clock_seconds('14:55:70')
        self.assertEqual(estimate_offset([(0., DAY-2), (2., 0), (5., 3), (8., 999)]), DAY-2)
        self.assertIsNone(estimate_offset([(0., 1), (20., 100)]))
        self.assertEqual(video_seconds('00:01:02.175'), 62.175)
        self.assertEqual(elapsed(119.9996), '02:00.000')

    def test_arrow_endpoint(self):
        image = np.zeros((140, 300, 3), dtype=np.uint8)
        cv.arrowedLine(image, (25, 70), (230, 80), (0, 0, 255), 4, tipLength=.14)
        self.assertGreater(arrow_tip(image)[0], 200)

    def test_detect_repeated_approach(self):
        with tempfile.TemporaryDirectory() as temp:
            source = Path(temp)/'repeated.mp4'
            rng = np.random.default_rng(42)
            course = rng.integers(0, 256, (48, 120, 160, 3), dtype=np.uint8)
            writer = cv.VideoWriter(str(source), cv.VideoWriter_fourcc(*'mp4v'), 12, (160, 120))
            self.assertTrue(writer.isOpened())
            for i in range(168):
                writer.write(course[i % len(course)])
            writer.release()
            video = Video(source)
            try:
                detected = detect(video, [1., 5.], None, 3, .7, 5/6)
                self.assertEqual([(round(t, 2), source) for t, _, source in detected],
                                 [(1., 'reference'), (5., 'reference'), (9., 'match'), (13., 'match')])
            finally:
                video.close()

    def test_vision_request_uses_local_image_chat_and_reads_only_the_answer(self):
        response = {'output': [{'type': 'reasoning', 'content': 'ignored'},
                               {'type': 'message', 'content': 'answer'}]}
        with patch('vision_review.urlopen', return_value=io.BytesIO(json.dumps(response).encode())) as send:
            self.assertEqual(ask_lm_studio('test-model', 'image', 4321), 'answer')
        request = send.call_args.args[0]
        self.assertEqual(request.full_url, 'http://127.0.0.1:4321/api/v1/chat')
        body = json.loads(request.data)
        self.assertEqual(body['model'], 'test-model')
        self.assertEqual(body['reasoning'], 'off')
        self.assertFalse(body['store'])
        self.assertEqual(body['input'][1], {'type': 'image', 'data_url': 'data:image/jpeg;base64,image'})

    def test_vision_review_validates_verdicts_and_frame_ids(self):
        times = [10.25, 10.75, 11.25]
        crossed = '{"verdict":"crossed","before":0,"after":1,"reason":"gate passed"}'
        self.assertEqual(parse_review(f'```json\n{crossed}\n```', times),
                         ('crossed', '10.250000', '10.750000', 'gate passed'))
        rejected = '{"verdict":"not_crossed","before":null,"after":null,"reason":"gate still ahead"}'
        self.assertEqual(parse_review(rejected, times), ('not_crossed', '', '', 'gate still ahead'))
        for bad in (None, '[]', crossed.replace(':0', ':true'), crossed.replace(':1', ':3'),
                    crossed.replace(':1', ':0'), rejected.replace('null', '0', 1)):
            with self.subTest(bad=bad):
                self.assertEqual(parse_review(bad, times)[:3], ('uncertain', '', ''))
        self.assertEqual(parse_review(crossed, [10.25, 10.25])[:3], ('uncertain', '', ''))

    def test_vision_mode_writes_advisory_csv_without_exporting(self):
        with tempfile.TemporaryDirectory() as temp:
            source = Path(temp)/'race.mp4'
            source.touch()
            args = Namespace(video=source, laps=3, threshold=.57, approach=2.5, crossings_csv=None,
                             scene_roi=None, video_times=True, start='1', end='5', min_lap=None,
                             max_lap=None, lm_studio_model='test-model', lm_studio_port=1234,
                             scan_only=False)
            video = Mock(fps=12., count=180)
            answers = [None, None, None,
                       '{"verdict":"not_crossed","before":null,"after":null,"reason":"gate ahead"}']
            with (patch('race_extractor.Video', return_value=video),
                  patch('race_extractor.detect', return_value=[(t, 1., 'match') for t in (1., 5., 9., 13.)]),
                  patch('vision_review.review_frames', return_value=('image', [12.5, 13.])),
                  patch('vision_review.ask_lm_studio', side_effect=answers),
                  patch('race_extractor.ffmpeg_export') as export):
                self.assertEqual(run(args), 0)
            export.assert_not_called()
            video.close.assert_called_once()
            self.assertTrue(source.with_name('race_race_crossings.csv').is_file())
            with source.with_name('race_race_vision_review.csv').open(newline='', encoding='utf-8') as file:
                reader = csv.DictReader(file)
                self.assertNotIn('video_seconds', reader.fieldnames)
                rows = list(reader)
            self.assertEqual([row['verdict'] for row in rows], ['uncertain']*3 + ['not_crossed'])
            self.assertEqual(rows[-1]['candidate_seconds'], '13.000000')
            self.assertEqual(rows[-1]['after_seconds'], '')

    def test_short_laps_keep_all_labels_for_three_seconds(self):
        self.assertEqual(list(crossing_labels([0, 1, 2.5, 4])), [
            (0, 3, 0, 'Start'), (1, 4, 1, 'Lap  00:01.000'),
            (2.5, 5.5, 2, 'Lap  00:01.500'), (4, 7, 0, 'End  00:04.000')])

    def test_export_three_laps_on_decoded_timestamps_with_a_frame_gap(self):
        with tempfile.TemporaryDirectory() as temp:
            source = Path(temp)/'variable.mp4'
            output = Path(temp)/'result.mp4'
            subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(), '-v', 'error', '-f', 'lavfi', '-i',
                            'color=c=black:s=640x360:r=25:d=16', '-vf', 'setpts=PTS+gte(N\\,150)',
                            '-fps_mode', 'passthrough', '-c:v', 'libx264', str(source)], check=True)
            video = Video(source)
            try:
                nominal = [i/video.fps for i in (113, 201, 299, 399)]
                crossings = [video.frame_timestamp(t) for t in nominal]
            finally:
                video.close()
            np.testing.assert_allclose(crossings, [4.52, 8.08, 12., 16.], atol=1e-6)
            ffmpeg_export(source, crossings, output)
            clip = Video(output)
            try:
                # Frame indices account for the source's missing frame after frame 149.
                onsets = []
                visible = False
                for index in range(clip.count):
                    ok, frame = clip.cap.read()
                    self.assertTrue(ok)
                    next_visible = frame[:70].max() > 200
                    if next_visible and not visible:
                        onsets.append(index)
                    visible = next_visible
                self.assertEqual(onsets, [75, 163, 261, 361])
                self.assertEqual(clip.count, 436)
                self.assertTrue(visible)
            finally:
                clip.close()

    def test_export_labels_duration_and_audio(self):
        try:
            exe = tesseract_path()
        except ValueError:
            exe = None
        with tempfile.TemporaryDirectory() as temp:
            source = Path(temp)/'source with spaces.mp4'
            output = Path(temp)/'result.mp4'
            ffmpeg = imageio_ffmpeg.get_ffmpeg_exe()
            subprocess.run([ffmpeg, '-v', 'error', '-f', 'lavfi', '-i', 'color=c=black:s=640x360:r=25',
                            '-f', 'lavfi', '-i', 'sine=frequency=440', '-t', '12', str(source)], check=True)
            ffmpeg_export(source, [4.52, 8.04, 11.96], output)
            clip = Video(output)
            try:
                self.assertAlmostEqual(clip.duration, 13.44, delta=.021)
                for t in (3, 5.96, 6.52, 9.48, 10.44, 13.40):
                    self.assertGreater(clip.frame(t)[:70].max(), 200, f'no label at {t}s')
                for t in (0, 2.96, 6, 6.48, 9.52, 10.40):
                    self.assertLess(clip.frame(t)[:70].max(), 20, f'unexpected label at {t}s')
                if exe:
                    for t, label in ((3, 'Start'), (6.52, 'Lap 00:03.520'), (13.40, 'End 00:07.440')):
                        frame = cv.resize(clip.frame(t)[:55], None, fx=2, fy=2)
                        self.assertIn(label, ' '.join(ocr(exe, frame, '--psm', '7').split()))
            finally:
                clip.close()
            subprocess.run([ffmpeg, '-v', 'error', '-i', str(output), '-map', '0:a:0', '-f', 'null', '-'], check=True)
            ffmpeg_export(source, [1, 4.52], output)
            clip = Video(output)
            try:
                self.assertAlmostEqual(clip.duration, 7.52, delta=.021)
                self.assertLess(clip.frame(.96)[:70].max(), 20)
                self.assertGreater(clip.frame(1)[:70].max(), 200)
            finally:
                clip.close()


if __name__ == '__main__':
    unittest.main()

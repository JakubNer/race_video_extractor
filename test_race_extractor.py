from pathlib import Path
import subprocess
import tempfile
import unittest

import cv2 as cv
import imageio_ffmpeg
import numpy as np

from clock_ocr import DAY, arrow_tip, clock_seconds, estimate_offset, ocr, tesseract_path
from race_extractor import Video, detect, elapsed, ffmpeg_export, rank_runs, video_seconds


class RaceTests(unittest.TestCase):
    def test_rank_overlapping_windows_and_cap_at_five(self):
        crossings = [(t, 1, 'test') for t in (0, 9, 17, 27, 37, 47, 57, 67, 77)]
        result = rank_runs(crossings, 2, 6, 12)
        self.assertEqual(result[:2], [[0, 9, 17], [9, 17, 27]])
        self.assertEqual(len(result), 5)
        self.assertEqual(rank_runs(crossings[:3], 2, 9, 12), [])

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
                            '-f', 'lavfi', '-i', 'sine=frequency=440', '-t', '8.5', str(source)], check=True)
            ffmpeg_export(source, [1, 4.5, 8.25], output)
            clip = Video(output)
            try:
                self.assertAlmostEqual(clip.duration, 10.25, delta=.08)
                # Start text for both lap starts; no label in either gap; End survives past EOF.
                for t in (.2, 3.7, 8.5, 10):
                    self.assertGreater(clip.frame(t)[:70].max(), 200)
                for t in (3.2, 6.9):
                    self.assertLess(clip.frame(t)[:70].max(), 20)
                if exe:
                    frame = cv.resize(clip.frame(8.5)[:55], None, fx=2, fy=2)
                    self.assertIn('00:07.250', ocr(exe, frame, '--psm', '7'))
            finally:
                clip.close()
            subprocess.run([ffmpeg, '-v', 'error', '-i', str(output), '-map', '0:a:0', '-f', 'null', '-'], check=True)


if __name__ == '__main__':
    unittest.main()

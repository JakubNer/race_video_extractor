from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

import cv2 as cv
import numpy as np

from clock_ocr import DAY, ClockMapper, clock_text, tesseract_path
from race_extractor import Video, reviewed_crossings
from race_reviewer import gate_examples, main, review, verify_candidates


class ReviewerTests(unittest.TestCase):
    def test_gate_labels_reject_too_few_and_out_of_order_then_wrap_midnight(self):
        video = Mock(duration=12., fps=10.)
        video.frame.side_effect = lambda ts: ts
        with patch('clock_ocr.read_clock', side_effect=lambda _, ts, roi: (DAY-5+int(ts)) % DAY):
            mapper = ClockMapper('tesseract', video, (0, 0, 10, 10))
            with patch('builtins.input', side_effect=['', '00:00:01,23:59:57',
                                                      '23:59:57,00:00:01', '00:00:04', '']):
                self.assertEqual(gate_examples(mapper), [2., 6., 9.])

    def test_ocr_locates_on_screen_time_in_generated_recording(self):
        try:
            exe = tesseract_path()
        except ValueError as error:
            self.skipTest(str(error))
        with tempfile.TemporaryDirectory() as temp:
            source = Path(temp) / 'clock.mp4'
            writer = cv.VideoWriter(str(source), cv.VideoWriter_fourcc(*'mp4v'), 10, (384, 120))
            self.assertTrue(writer.isOpened())
            try:
                for i in range(80):
                    frame = np.zeros((120, 384, 3), dtype=np.uint8)
                    cv.putText(frame, clock_text(14*3600+i//10), (15, 79), cv.FONT_HERSHEY_SIMPLEX,
                               2, (255, 255, 255), 3, cv.LINE_AA)
                    writer.write(frame)
            finally:
                writer.release()
            video = Video(source)
            try:
                mapper = ClockMapper(exe, video, (4, 24, 350, 76))
                self.assertEqual(mapper.locate(14*3600+3), 3.)
            finally:
                video.close()

    def test_source_only_workflow_opens_player_saves_and_exports_one_lap(self):
        with tempfile.TemporaryDirectory() as temp:
            source = Path(temp) / 'race video.mp4'
            source.write_bytes(b'original')
            video = Mock(duration=180.)
            video.frame_timestamp.side_effect = lambda ts: ts
            mapper = Mock(offset=12*3600)
            mapper.locate.side_effect = lambda target: target-mapper.offset
            candidates = [(10., 1., 'reference'), (42., 1., 'reference'), (73., 1., 'reference')]
            inputs = ['y', '12:00:10,12:00:42,12:01:13', '', 'k', 'c', '12:00:41', 'k', 'r',
                      '12:00:41', '', 'y', 'y', '3', '1']
            with (patch('sys.argv', ['race_reviewer.py']),
                  patch('race_reviewer.choose_recording', return_value=source),
                  patch('race_reviewer.open_recording') as player,
                  patch('race_reviewer.Video', return_value=video),
                  patch('race_reviewer.choose_clock_area', return_value=(0, 0, 10, 10)),
                  patch('race_reviewer.tesseract_path', return_value='tesseract'),
                  patch('race_reviewer.ClockMapper', return_value=mapper),
                  patch('race_reviewer.detect', return_value=list(reversed(candidates))) as scan,
                  patch('race_extractor.ffmpeg_export') as render,
                  patch('builtins.input', side_effect=inputs)):
                self.assertEqual(main(), 0)
            path = source.resolve()
            player.assert_called_once_with(path)
            scan.assert_called_once_with(video, [10, 42, 73], None, .55*32, .57, 2.5)
            render.assert_called_once_with(path, [10., 41.], path.with_name('race video_race_top01_1lap_00m31.000s.mp4'))
            saved = path.with_name('race video_race_reviewed_crossings.csv')
            self.assertEqual(reviewed_crossings(saved), [(10., 1., 'reviewed'), (41., 1., 'reviewed')])
            self.assertEqual(path.read_bytes(), b'original')
            video.close.assert_called_once()

    def test_can_add_missed_crossing_and_reopen_recording(self):
        video = Mock(duration=60.)
        video.frame_timestamp.return_value = 5.
        mapper = Mock(offset=0)
        path = Path('recording.mp4')
        with (patch('builtins.input', side_effect=['o', 'k', '00:00:05', '']),
              patch('race_reviewer.open_recording') as player):
            result = verify_candidates(path, video, mapper, [10., 20.], [(10., 1., 'match')], 'qwen')
        self.assertEqual(result, [5., 10.])
        player.assert_called_once_with(path)
        mapper.locate.assert_called_once_with(5)

    def test_qwen_advice_only_changes_crossing_when_accepted(self):
        answer = '{"verdict":"crossed","before":0,"after":1,"reason":"passed the gate"}'
        for response, inputs, expected in ((answer, ['q', '', 'n', 'k', ''], 10.),
                                            (answer, ['q', 'qwen-custom', 'y', 'k', ''], 11.),
                                            (ValueError('offline'), ['q', '', 'k', ''], 10.)):
            with self.subTest(expected=expected, response=response):
                with (patch('builtins.input', side_effect=inputs),
                      patch('race_reviewer.review_frames', return_value=('image', [9., 11.])),
                      patch('race_reviewer.ask_lm_studio') as model):
                    if isinstance(response, Exception):
                        model.side_effect = response
                    else:
                        model.return_value = response
                    result = verify_candidates(Path('race.mp4'), Mock(duration=60.), Mock(offset=0),
                                               [10., 20.], [(10., 1., 'match')], 'qwen-default')
                self.assertEqual(result, [expected])
                model.assert_called_once_with(inputs[1] or 'qwen-default', 'image', 1234)

    def test_declining_save_preserves_previous_csv_and_does_not_export(self):
        with tempfile.TemporaryDirectory() as temp:
            source = Path(temp) / 'race.mp4'
            source.touch()
            saved = source.with_name('race_race_reviewed_crossings.csv')
            saved.write_bytes(b'previous review')
            with (patch('builtins.input', side_effect=['n', 'n']),
                  patch('race_reviewer.Video', return_value=Mock(duration=60.)),
                  patch('race_reviewer.choose_clock_area', return_value=(0, 0, 10, 10)),
                  patch('race_reviewer.tesseract_path'), patch('race_reviewer.ClockMapper', return_value=Mock(offset=0)),
                  patch('race_reviewer.gate_examples', return_value=[10., 20.]),
                  patch('race_reviewer.detect'), patch('race_reviewer.verify_candidates', return_value=[10., 20.]),
                  patch('race_reviewer.export_runs') as export):
                review(source, 'qwen')
            export.assert_not_called()
            self.assertEqual(saved.read_bytes(), b'previous review')


if __name__ == '__main__':
    unittest.main()

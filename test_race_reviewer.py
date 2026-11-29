from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from race_extractor import reviewed_crossings
from race_reviewer import gate_examples, main, review, verify_candidates


class ReviewerTests(unittest.TestCase):
    def test_gate_examples_require_elapsed_hh_mm_ss_in_playback_order(self):
        video = Mock(duration=4000.)
        inputs = ['', '00:01:15, 00:00:15', '00:00:60', '14:55:07', '0:15',
                  '00:00:15, 00:01:15', '01:00:00', '']
        with patch('builtins.input', side_effect=inputs):
            self.assertEqual(gate_examples(video), [15., 75., 3600.])

    def test_source_only_workflow_opens_player_saves_and_exports_one_lap(self):
        with tempfile.TemporaryDirectory() as temp:
            source = Path(temp) / 'race video.mp4'
            source.write_bytes(b'original')
            video = Mock(duration=180.)
            video.frame_timestamp.side_effect = lambda ts: ts
            candidates = [(10., 1., 'reference'), (42., 1., 'reference'), (73., 1., 'reference')]
            inputs = ['', '00:03:00', '00:00:42,00:00:10', '00:00:10,00:00:42,00:01:13,', '',
                      'n', 'k', 'c', '00:00:41', 'k', 'r', '00:00:41', '', 'y', 'y', '3', '1']
            with (patch('sys.argv', ['race_reviewer.py']),
                  patch('race_reviewer.choose_recording', return_value=source),
                  patch('race_reviewer.open_recording') as player,
                  patch('race_reviewer.Video', return_value=video),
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

    def test_cancel_at_first_crossing_closes_video_without_scanning(self):
        with tempfile.TemporaryDirectory() as temp:
            source = Path(temp) / 'race.mp4'
            source.touch()
            video = Mock(duration=60.)
            with (patch('sys.argv', ['race_reviewer.py', str(source)]),
                  patch('builtins.input', side_effect=['n', KeyboardInterrupt]),
                  patch('race_reviewer.Video', return_value=video),
                  patch('race_reviewer.detect') as scan):
                self.assertEqual(main(), 130)
            scan.assert_not_called()
            video.close.assert_called_once()

    def test_can_add_missed_crossing_by_player_timeline(self):
        video = Mock(duration=60.)
        video.frame_timestamp.side_effect = lambda ts: ts+.125
        with patch('builtins.input', side_effect=['k', '00:01:00', '00:00:05', '']):
            result = verify_candidates(Path('recording.mp4'), video, [(10., 1., 'match')], {})
        self.assertEqual(result, [5.125, 10.])
        video.frame_timestamp.assert_called_once_with(5.)

    def test_can_add_missed_crossing_and_reopen_recording(self):
        video = Mock(duration=60.)
        video.frame_timestamp.return_value = 5.
        path = Path('recording.mp4')
        with (patch('builtins.input', side_effect=['o', 'k', '00:00:05', '']),
              patch('race_reviewer.open_recording') as player):
            result = verify_candidates(path, video, [(10., 1., 'match')], {})
        self.assertEqual(result, [5., 10.])
        player.assert_called_once_with(path)
        video.frame_timestamp.assert_called_once_with(5.)

    def test_vision_pass_precedes_manual_review_and_falls_back_if_offline(self):
        crossed = '{"verdict":"crossed","before":0,"after":1,"reason":"passed the gate"}'
        rejected = '{"verdict":"not_crossed","before":null,"after":null,"reason":"no passage"}'
        candidates = [(10., 1., 'reference'), (20., 1., 'match')]
        for offline, selection in ((False, 'custom-vision'), (True, '')):
            with self.subTest(offline=offline), tempfile.TemporaryDirectory() as temp:
                source = Path(temp) / 'race.mp4'
                source.touch()
                video = Mock(duration=60.)
                output = StringIO()
                inputs = iter(['n', '00:00:10, 00:00:20', '', selection, 'k', 'k', '', 'n'])

                def answer(prompt):
                    if '[k]eep' in prompt:
                        self.assertEqual(model.call_count, 1 if offline else 2)
                        self.assertIn('Crossing candidates in playback order:', output.getvalue())
                    return next(inputs)

                with (patch('builtins.input', side_effect=answer) as prompts,
                      patch('race_reviewer.Video', return_value=video),
                      patch('race_reviewer.detect', return_value=candidates[::-1]),
                      patch('race_reviewer.review_frames', return_value=('image', [9., 11.])) as frames,
                      patch('race_reviewer.ask_lm_studio', side_effect=[ValueError('offline')] if offline
                            else [crossed, rejected]) as model, redirect_stdout(output)):
                    review(source, 'race-vision', 4321)
                self.assertEqual(frames.call_args_list[0].args, (video, 10., [10., 20.]))
                self.assertEqual(model.call_args_list[0].args, (selection or 'race-vision', 'image', 4321))
                self.assertIn('Local LM Studio vision model', prompts.call_args_list[3].args[0])
                self.assertIn('Vision review stopped' if offline else 'not_crossed: no passage', output.getvalue())
                self.assertIn('Final crossings in playback order:\n  Video 00:00:10\n  Video 00:00:20', output.getvalue())
                self.assertFalse(source.with_name('race_race_reviewed_crossings.csv').exists())

    def test_list_sorts_corrected_times_and_suggestion_requires_keep(self):
        candidates = [(10., 1., 'reference'), (20., 1., 'match'), (30., 1., 'match')]
        video = Mock(duration=60.)
        video.frame_timestamp.return_value = 5.
        advice = {3: ('crossed', '29', '31', 'passed the gate')}
        output = StringIO()
        with (patch('builtins.input', side_effect=['r', 'c', '00:00:05', 'k', 's', 'l', 'k', '']),
              redirect_stdout(output)):
            result = verify_candidates(Path('race.mp4'), video, candidates, advice)
        self.assertEqual(result, [5., 31.])
        self.assertIn('Current crossings in playback order:\n  00:00:05 (match, kept)\n'
                      '  00:00:10 (reference, rejected)\n  00:00:31 (match, pending)', output.getvalue())

    def test_declining_save_preserves_previous_csv_and_does_not_export(self):
        with tempfile.TemporaryDirectory() as temp:
            source = Path(temp) / 'race.mp4'
            source.touch()
            saved = source.with_name('race_race_reviewed_crossings.csv')
            saved.write_bytes(b'previous review')
            with (patch('builtins.input', side_effect=['n', 'n', 'n']),
                  patch('race_reviewer.Video', return_value=Mock(duration=60.)),
                  patch('race_reviewer.gate_examples', return_value=[10., 20.]),
                  patch('race_reviewer.detect'), patch('race_reviewer.verify_candidates', return_value=[10., 20.]),
                  patch('race_reviewer.export_runs') as export):
                review(source, 'qwen')
            export.assert_not_called()
            self.assertEqual(saved.read_bytes(), b'previous review')


if __name__ == '__main__':
    unittest.main()

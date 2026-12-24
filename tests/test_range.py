from pathlib import Path
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from io import StringIO

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'scripts'))
import worker


class RangeModeTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name);self.config=self.root/'blur_config.ini'
        self.config.write_text('; keep user comments\n[bridge]\nenabled=1\n[blur]\nprocessing_mode = clip\nprocessing_mode_auto = false\namount=1\n',encoding='utf-8')
        self.source=self.root/'source.mp4';self.source.write_bytes(b'test')

    def select(self,source_start,source_dur,start,dur,requested='clip',auto=False):
        with redirect_stdout(StringIO()): return worker.select_mode(self.config,self.source,requested,
            {'source_start':source_start,'source_dur':source_dur,'target_start':start,'target_dur':dur},auto)

    def modes(self):
        return [line.strip() for line in self.config.read_text(encoding='utf-8').splitlines() if line.strip().startswith('processing_mode')]

    def test_default_first_task_is_clip(self):
        self.assertEqual(self.select(60_000_000,5_000_000,66_433_333,11_000_000),('clip',False))
        self.assertEqual(self.modes(),['processing_mode = clip','processing_mode_auto = false'])
        state=json.loads((self.root/'blur_range_state.json').read_text(encoding='utf-8'))
        record=next(iter(state['sources'].values()))[0]
        self.assertEqual((record['target_start'],record['target_dur'],record['mode']),(66_433_333,11_000_000,'clip'))

    def test_clip_mapping_metadata_does_not_change_render_mode(self):
        self.select(60_000_000,5_000_000,66_433_333,11_000_000)
        # Only the second pair (clip mapping metadata) differs. The actual native
        # render window stays the same, so this remains the same clip-mode task.
        self.assertEqual(self.select(61_000_000,4_000_000,66_433_333,11_000_000),('clip',False))

    def test_retry_and_render_window_subset_stay_clip(self):
        self.select(60_000_000,5_000_000,66_433_333,11_000_000)
        self.assertEqual(self.select(60_000_000,5_000_000,66_433_333,11_000_000),('clip',False))
        self.assertEqual(self.select(60_000_000,5_000_000,66_500_000,8_000_000),('clip',False))

    def test_extend_right_auto_promotes_and_persists_effective_mode(self):
        self.select(60_000_000,5_000_000,66_433_333,11_000_000)
        self.assertEqual(self.select(60_000_000,5_000_000,66_433_333,13_000_000),('full',True))
        self.assertEqual(self.modes(),['processing_mode = full','processing_mode_auto = true'])
        self.assertIn('; keep user comments',self.config.read_text(encoding='utf-8'))
        self.assertEqual(self.select(60_000_000,5_000_000,66_433_333,13_000_000,'full',True),('full',False))
        self.assertEqual(self.select(80_000_000,2_000_000,90_000_000,3_000_000,'full',True),('clip',False))
        self.assertEqual(self.modes(),['processing_mode = clip','processing_mode_auto = false'])

    def test_head_earlier_auto_promotes(self):
        self.select(60_000_000,5_000_000,66_433_333,11_000_000)
        self.assertEqual(self.select(60_000_000,5_000_000,65_000_000,13_000_000),('full',True))

    def test_explicit_full_is_global_until_user_changes_it(self):
        self.config.write_text(self.config.read_text().replace('processing_mode = clip','processing_mode = full'))
        self.assertEqual(self.select(60_000_000,5_000_000,66_433_333,11_000_000,'full',False),('full',False))
        self.assertEqual(self.modes(),['processing_mode = full','processing_mode_auto = false'])
        other=self.root/'other.mp4';other.write_bytes(b'other')
        with redirect_stdout(StringIO()):
            effective,_=worker.select_mode(self.config,other,'full',{'source_start':5_000_000,'source_dur':2_000_000,'target_start':9_000_000,'target_dur':2_000_000},False)
        self.assertEqual(effective,'full')

    def test_manual_clip_resets_promoted_clip_baseline(self):
        self.select(60_000_000,5_000_000,66_433_333,11_000_000)
        self.select(60_000_000,6_000_000,66_433_333,13_000_000)
        self.config.write_text(self.config.read_text().replace('processing_mode = full','processing_mode = clip').replace('processing_mode_auto = true','processing_mode_auto = false'))
        self.assertEqual(self.select(60_000_000,6_000_000,66_433_333,13_000_000,'clip',False),('clip',False))

    def test_clip_filter_preserves_native_render_window_timing(self):
        rate=worker.Fraction(60)
        expected='trim=start_frame=120:end_frame=300,setpts=PTS-STARTPTS,tpad=stop_mode=clone:stop=2'
        self.assertEqual(worker.timeline_filter(rate,120,180),expected)
        self.assertEqual(worker.timeline_filter(rate,120,180,180),expected)
        with self.assertRaises(ValueError): worker.timeline_filter(rate,120,180,240)
        self.assertNotIn('fps=',expected)

    def test_range_arguments_are_all_or_nothing(self):
        class Args: pass
        a=Args()
        for name,value in [('source_start_us',None),('source_duration_us',None),('target_duration_us',None),('target_start_us',None)]: setattr(a,name,value)
        self.assertIsNone(worker.parse_range(a))
        a.source_start_us=0;a.source_duration_us=1;a.target_duration_us=1
        self.assertEqual(worker.parse_range(a)['source_start'],0)
        a.source_duration_us=None
        with self.assertRaises(ValueError): worker.parse_range(a)


if __name__=='__main__': unittest.main()

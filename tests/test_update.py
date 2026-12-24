from pathlib import Path
import json
import sys
import tempfile
import unittest
from unittest.mock import patch as mock

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
import patch


class UpdateTests(unittest.TestCase):
    def fixture(self,root):
        runtime=root/'runtime';runtime.mkdir()
        backup=runtime/'backup';backup.mkdir()
        originals={'JianyingPro.exe':b'exe','videoeditor.dll':b'original-render','VECreator.dll':b'original-ui'}
        for name,data in originals.items(): (backup/name).write_bytes(data)
        installed={'JianyingPro.exe':b'exe','videoeditor.dll':b'patched-render','VECreator.dll':b'old-ui',
                   'JianyingBlurBridge.dll':b'old-bridge','blur_bridge/BlurPanel.qml':b'old-panel',
                   'blur_bridge/worker.py':b'old-worker'}
        for name,data in installed.items():
            target=runtime/name;target.parent.mkdir(parents=True,exist_ok=True);target.write_bytes(data)
        m={'schema':1,'backup':str(backup),'original_sha256':{k:patch.digest(v) for k,v in originals.items()},
           'patched_sha256':patch.digest(b'patched-render'),'panel_sha256':patch.digest(b'old-ui'),
           'deployed_sha256':{k:patch.digest(v) for k,v in installed.items() if k not in originals}}
        (runtime/'blur_patch_manifest.json').write_text(json.dumps(m))
        (runtime/'blur_config.ini').write_bytes(b'user-settings')
        new={'JianyingBlurBridge.dll':b'new-bridge','blur_bridge/BlurPanel.qml':b'new-panel',
             'blur_bridge/BlurCheckBox.qml':b'white-checkbox','blur_bridge/worker.py':b'fixed-progress'}
        return runtime,backup,installed,new

    def test_update_preserves_originals_config_and_tracks_dependencies(self):
        with tempfile.TemporaryDirectory() as temp:
            runtime,backup,installed,new=self.fixture(Path(temp))
            with mock.object(patch,'ensure_closed'),mock.object(patch,'deployment_files',return_value=new),mock.object(patch,'patch_panel',return_value=b'new-ui'):
                patch.update(runtime/'JianyingPro.exe')
            self.assertEqual((runtime/'blur_config.ini').read_bytes(),b'user-settings')
            self.assertEqual((backup/'VECreator.dll').read_bytes(),b'original-ui')
            self.assertEqual((runtime/'JianyingPro.exe').read_bytes(),b'exe')
            self.assertEqual((runtime/'videoeditor.dll').read_bytes(),b'patched-render')
            m=json.loads((runtime/'blur_patch_manifest.json').read_text())
            self.assertEqual(m['panel_sha256'],patch.digest(b'new-ui'))
            for name,data in new.items():
                self.assertEqual((runtime/name).read_bytes(),data)
                self.assertEqual(m['deployed_sha256'][name],patch.digest(data))

    def test_locked_dll_rolls_back_prior_replacements(self):
        with tempfile.TemporaryDirectory() as temp:
            runtime,backup,installed,new=self.fixture(Path(temp))
            before=(runtime/'blur_patch_manifest.json').read_bytes()
            replace=Path.replace
            def locked(path,target):
                if target.resolve()==(runtime/'VECreator.dll').resolve(): raise PermissionError('Simulated editor DLL lock')
                return replace(path,target)
            with mock.object(patch,'ensure_closed'),mock.object(patch,'deployment_files',return_value=new),mock.object(patch,'patch_panel',return_value=b'new-ui'),mock.object(Path,'replace',locked):
                with self.assertRaises(PermissionError): patch.update(runtime/'JianyingPro.exe')
            for name,data in installed.items(): self.assertEqual((runtime/name).read_bytes(),data)
            self.assertFalse((runtime/'blur_bridge/BlurCheckBox.qml').exists())
            self.assertEqual((runtime/'blur_patch_manifest.json').read_bytes(),before)

    def test_worker_live_update_is_atomic_and_preserves_other_files(self):
        with tempfile.TemporaryDirectory() as temp:
            runtime,backup,installed,new=self.fixture(Path(temp))
            manifest=runtime/'blur_patch_manifest.json'
            before=json.loads(manifest.read_text())
            with mock.object(patch,'prepare_update',return_value=(before,dict(new))):
                patch.update_worker(runtime/'JianyingPro.exe')
            self.assertEqual((runtime/'blur_bridge/worker.py').read_bytes(),b'fixed-progress')
            after=json.loads(manifest.read_text())
            self.assertEqual(after['deployed_sha256']['blur_bridge/worker.py'],patch.digest(b'fixed-progress'))
            for name in ('JianyingBlurBridge.dll','blur_bridge/BlurPanel.qml'):
                self.assertEqual((runtime/name).read_bytes(),installed[name])
            old=list((backup/'updates').glob('*/worker.py'))
            self.assertEqual(len(old),1)
            self.assertEqual(old[0].read_bytes(),b'old-worker')
            self.assertEqual((runtime/'blur_config.ini').read_bytes(),b'user-settings')

    def test_tampered_installation_rejected(self):
        with tempfile.TemporaryDirectory() as temp:
            runtime,backup,installed,new=self.fixture(Path(temp))
            (runtime/'VECreator.dll').write_bytes(b'changed-by-another-program')
            with self.assertRaisesRegex(RuntimeError,'Installed binary changed'):
                patch.prepare_update(runtime/'JianyingPro.exe')


if __name__=='__main__': unittest.main()

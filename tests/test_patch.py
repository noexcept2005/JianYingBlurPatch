import importlib.util
from pathlib import Path
import struct
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from io import BytesIO, StringIO
from types import SimpleNamespace
from unittest.mock import patch as mock

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'scripts'))
import patch
import worker

class PatchTests(unittest.TestCase):
    def test_rejects_unknown_binary(self):
        with self.assertRaises(ValueError): patch.patch(b'not the supported DLL')

    def test_actual_local_binary(self):
        source=patch.DEFAULT_EXE.parent/'videoeditor.dll'
        if not source.exists(): self.skipTest('Local supported DLL unavailable')
        data=source.read_bytes()
        if patch.digest(data)!=patch.ORIGINAL_HASH:
            backups=sorted((source.parent/'blur_patch_backup').glob('*/videoeditor.dll'))
            if not backups: self.skipTest('Original DLL unavailable')
            data=backups[-1].read_bytes()
        result=patch.patch(data)
        pe=patch.PE(result)
        self.assertEqual(pe.sections[-1][0].rstrip(b'\0'),b'.blrp')
        # Every call resolves into the new executable section and thence its IAT.
        for variant,(rva,_) in enumerate(patch.SITES):
            offset=pe.offset(rva)
            self.assertEqual(result[offset],0xe8)
            target=rva+5+struct.unpack_from('<i',result,offset+1)[0]
            thunk=pe.offset(target)
            self.assertEqual(result[thunk:thunk+4],b'\x48\x89\xe9\xba')
            self.assertEqual(struct.unpack_from('<I',result,thunk+4)[0],variant)
            iat=target+14+struct.unpack_from('<i',result,thunk+10)[0]
            name_rva=struct.unpack_from('<Q',result,pe.offset(iat))[0]
            self.assertEqual(result[pe.offset(name_rva)+2:pe.offset(name_rva)+9],b'Bridge\0')
        with self.assertRaises(ValueError): patch.patch(result)
        # Patching changes only header metadata and the two intended instructions.
        a,b=patch.PE(data),patch.PE(result)
        for section in a.sections:
            _,_,start,size,raw=section
            original=bytearray(data[raw:raw+size]); modified=result[raw:raw+size]
            for rva,_ in patch.SITES:
                if start<=rva<start+size:
                    relative=rva-start; original[relative:relative+5]=modified[relative:relative+5]
            self.assertEqual(original,modified)

class WorkerTests(unittest.TestCase):
    def test_startup_retry_is_limited_to_fail_fast_before_progress(self):
        for first_code,first_output,expected_calls in (
            (0xc0000409,b'',2), (0xc0000409,b'5%\n',1), (2,b'',1)):
            with self.subTest(code=first_code,output=first_output), tempfile.TemporaryDirectory() as temp:
                def process(code,output):
                    return SimpleNamespace(stdout=BytesIO(output),wait=lambda:code,poll=lambda:code)
                attempts=[process(first_code,first_output),process(0,b'100%\n')]
                with mock.object(worker.subprocess,'Popen',side_effect=attempts) as launch, mock.object(worker.time,'sleep'):
                    code=worker.run_cli(['blur-cli.exe'],Path(temp),{},Path(temp)/'cli.log',100,1)
                self.assertEqual(launch.call_count,expected_calls)
                self.assertEqual(code,0 if expected_calls==2 else first_code)

    def test_task_config_keeps_user_settings_untouched(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);settings=root/'user';settings.mkdir()
            original='[blur v2.45]\ncheck for updates: true\ngpu type (nvidia/amd/intel): amd\n'
            (settings/'blur.cfg').write_text(original)
            (settings/'presets.cfg').write_text('user-presets')
            env=worker.task_environment(root/'task',settings,'[blur v2.45]\nblur amount: 1\n')
            copied=Path(env['APPDATA'])/'blur'
            self.assertIn('check for updates: false',(copied/'blur.cfg').read_text())
            self.assertIn('gpu type (nvidia/amd/intel): amd',(copied/'blur.cfg').read_text())
            self.assertEqual((settings/'blur.cfg').read_text(),original)
            self.assertEqual((copied/'presets.cfg').read_text(),'user-presets')

    def test_progress(self):
        self.assertEqual(worker.progress_value('\x1b[32mRender: 38.2%\x1b[0m',120),38.2)
        self.assertEqual(worker.progress_value('Frame: 20/100',120),20)
        self.assertEqual(worker.progress_value('frame= 60 fps=120',120),50)
        self.assertIsNone(worker.progress_value('No progress',120))

    def test_real_blur_log_does_not_treat_settings_as_progress(self):
        # Captured from installed Blur v2.45 with final config: output 60 FPS,
        # interpolation 240 FPS. The 100% settings line used to become P 99.
        with tempfile.TemporaryDirectory() as temp:
            class Stream:
                def __init__(self, data): self.data=data; self.offset=0
                def read(self, n):
                    chunk=self.data[self.offset:self.offset+n]
                    self.offset+=len(chunk)
                    return chunk
            lines=(
                b"Queued 'smoke-input' for render, outputting to 'render.mp4'\r\n"
                b"Rendering 'smoke-input'\r\n\r\nRender settings:\r\n"
                b"Interpolated to 240fps with 1.00 timescale\r\n"
                b"Motion blurred to 60fps (100%)\r\nRendered at 1.00 speed with crf 16\r\n"
                b"0.8% complete (1/119)\r\n"
                b"100.0% complete (119/119, 332.83 fps)\r\nrender finished in 0.35s\r\n")
            process=SimpleNamespace(stdout=Stream(lines),wait=lambda:0,poll=lambda:0)
            emitted=StringIO()
            with mock.object(worker.subprocess,'Popen',return_value=process), redirect_stdout(emitted):
                self.assertEqual(worker.run_cli(['blur-cli.exe'],Path(temp),{},Path(temp)/'cli.log',120,0),0)
            progress=[line for line in emitted.getvalue().splitlines() if line.startswith('P ')]
            self.assertEqual(progress,['P 0.840','P 99.000'])
            self.assertIn(b'Motion blurred to 60fps (100%)',(Path(temp)/'cli.log').read_bytes())

    def test_blur_settings_percentages_are_not_progress(self):
        for line in ('Motion blurred to 60fps (100%)','Motion blurred to 60fps (400%)',
                     "Queued '100% view' for render",'Interpolated to 240fps with 1.00 timescale'):
            self.assertIsNone(worker.progress_value(line,120),line)
        self.assertAlmostEqual(worker.progress_value('39.5% complete (237/600, 88.0 fps)',600),39.5)
        self.assertEqual(worker.progress_value('100.0% complete (600/600, 88.0 fps)',600),99.0)

    def test_config_overrides(self):
        result=worker.make_config('[blur v2.45]\npreview: true\nquality: 16\n',{'preview':'false','blur output fps':'60'})
        self.assertIn('preview: false',result)
        self.assertNotIn('preview: true',result)
        self.assertIn('quality: 16',result)
        self.assertEqual(result.count('blur output fps:'),1)

if __name__=='__main__': unittest.main()

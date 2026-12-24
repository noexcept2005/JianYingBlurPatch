from pathlib import Path
import hashlib
import re
import struct
import sys
import unittest
import zlib

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'scripts'))
import panel_patch
import patch

class PanelTests(unittest.TestCase):
    def test_unknown_binary_rejected(self):
        with self.assertRaises(ValueError): panel_patch.patch_panel(b'unknown',Path('panel.qml'))

    def test_local_resource_replacement_is_contained(self):
        directory=patch.DEFAULT_EXE.parent
        source=directory/'VECreator.dll'
        if not source.exists(): self.skipTest('Local Jianying unavailable')
        data=source.read_bytes()
        if hashlib.sha256(data).hexdigest()!=panel_patch.HOST_HASH:
            backups=sorted((directory/'blur_patch_backup').glob('*/VECreator.dll'))
            if not backups: self.skipTest('Original VECreator unavailable')
            data=backups[-1].read_bytes()
        result=panel_patch.patch_panel(data,Path('local/中文/BlurPanel.qml'))
        offset=panel_patch.RESOURCE_OFFSET
        stored=struct.unpack_from('>I',data,offset)[0]
        actual,raw_size=struct.unpack_from('>II',result,offset)
        text=zlib.decompress(result[offset+8:offset+4+actual])
        self.assertEqual(len(text),raw_size)
        self.assertIn(b'Loader',text)
        self.assertIn(b'ParamSettingSliderViewEx',text)
        self.assertIn(b'VEComboBox',text)
        self.assertIn(b'viewModel.updateMotionBlurEnable(!checked)',text)
        self.assertIn(b'b.item.prepareNative()',text)
        self.assertIn(b'Loader',text)
        self.assertIn(b'file:///E:/Wormwaker',text)
        self.assertIn(b'%E4%B8%AD%E6%96%87/BlurPanel.qml',text)
        self.assertIn(b'clip:false\ndataHeight:items.height+(b.item?b.implicitHeight+20:0)',text)
        self.assertLessEqual(actual,stored)
        self.assertEqual(len(data),len(result))
        cache=panel_patch.CACHE_NAME_OFFSET
        length=len(panel_patch.CACHE_NAME)
        self.assertEqual(data[:cache],result[:cache])
        self.assertEqual(data[cache+length:offset],result[cache+length:offset])
        self.assertEqual(result[cache:cache+length],'VideoMotionBlurVie_.qml'.encode('utf-16-le'))
        timestamp=panel_patch.RESOURCE_TIMESTAMP_OFFSET
        self.assertEqual(data[offset+4+stored:timestamp],result[offset+4+stored:timestamp])
        self.assertEqual(data[timestamp+8:],result[timestamp+8:])
        expected=panel_patch.resource_timestamp(text)
        self.assertEqual(struct.unpack_from('>Q',result,timestamp)[0],expected)
        self.assertNotEqual(data[timestamp:timestamp+8],result[timestamp:timestamp+8])
        self.assertNotEqual(expected,panel_patch.resource_timestamp(text+b'\n// updated host'))
        self.assertEqual(expected,panel_patch.resource_timestamp(text))

    def test_every_panel_setting_has_ini_default(self):
        import configparser
        cfg=configparser.ConfigParser();cfg.read(ROOT/'blur_config.ini',encoding='utf-8')
        text=(ROOT/'ui/BlurPanel.qml').read_text(encoding='utf-8')
        fields=re.findall(r'property (?:string|double|int|bool) (\w+):',text.split('function save')[0].split('Settings {')[1])
        for name in fields:
            self.assertIn(name,cfg['blur'])

if __name__=='__main__': unittest.main()

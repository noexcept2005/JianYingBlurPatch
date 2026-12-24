"""Attach an external Blur section below the original motion-blur controls.

The proprietary original QML is read from the verified local backup at install
time. Only formatting/comments are removed and two tiny hooks are injected;
no original component or vendor source is redistributed in this repository.
"""
import hashlib
import json
from pathlib import Path
import struct
import zlib

HOST_HASH = 'ed9c11142b3a3916de203b7c220863451a4fa2e06d07753f5651ccc4b72019d3'
RESOURCE_OFFSET = 0x6e1fb17
CACHE_NAME_OFFSET = 0x69aed98
CACHE_NAME = 'VideoMotionBlurView.qml'.encode('utf-16-le')
RESOURCE_NODE_OFFSET = 0x6ea7fc0
RESOURCE_TIMESTAMP_OFFSET = RESOURCE_NODE_OFFSET + 14
RESOURCE_NODE = bytes.fromhex('00005ab0000100000001004705170000018f05e11e4e')


def resource_timestamp(replacement: bytes) -> int:
    original = struct.unpack_from('>Q', RESOURCE_NODE, 14)[0]
    return original + 1 + int.from_bytes(hashlib.sha256(replacement).digest()[:5], 'big')


def augment_native_source(source: bytes, panel_path: Path) -> bytes:
    text = source.decode('utf-8')
    if 'PanelSettingsGroup' not in text or 'onCheckBtnClicked' not in text or 'dataHeight: items.height' not in text:
        raise ValueError('Unexpected original motion-blur panel; refusing to modify vendor QML')
    # Indentation/comments do not affect QML. Removing them from the in-memory
    # installed copy makes room in the verified compressed resource slot.
    def without_comment(line):
        quote = None
        escaped = False
        for index, char in enumerate(line):
            if quote:
                if escaped:
                    escaped = False
                elif char == '\\':
                    escaped = True
                elif char == quote:
                    quote = None
            elif char in ('\"', "'"):
                quote = char
            elif char == '/' and line[index:index+2] == '//':
                return line[:index]
        return line
    text = '\n'.join(clean for original_line in text.splitlines()
                      if (clean := without_comment(original_line).strip())) + '\n'
    old = 'onCheckBtnClicked: {\nviewModel.updateMotionBlurEnable(!checked)\n}'
    new = ('onCheckBtnClicked: {\nif (b.item) b.item.prepareNative()\n'
           'viewModel.updateMotionBlurEnable(!checked)\n}')
    if text.count(old) != 1:
        raise ValueError('Native checkbox handler mismatch')
    text = text.replace(old, new, 1)
    # Keep the vendor PanelSettingsGroup as the root type. Its inline component
    # scope must not be wrapped in another QML file/root. Instead, hide only its
    # native controls on collapse and disable root clipping so the appended card
    # stays independently visible. A short timer restores reserved height after
    # the vendor's 100 ms collapse animation finishes.
    declaration = 'dataHeight: items.height'
    if text.count(declaration) != 1:
        raise ValueError('Native dataHeight mismatch')
    text = text.replace(declaration, 'clip:false\ndataHeight:items.height+(b.item?b.implicitHeight+20:0)', 1)
    controls = 'enabled: parent.checked'
    if text.count(controls) != 1:
        raise ValueError('Native controls enabled binding mismatch')
    text = text.replace(controls, controls + '\nvisible:!root.collapsed', 1)
    url = json.dumps(panel_path.resolve().as_uri())
    loader = f"""Loader {{
id: b
y:items.y+items.height+20
width: parent.width
source: {url}
onLoaded: {{
item.nativeModel = root.viewModel
item.taskEnabled = Qt.binding(() => root.checked)
}}
}}
"""
    end = text.rfind('}')
    if end < 0:
        raise ValueError('Unterminated original QML')
    return (text[:end] + loader + '}\n').encode('utf-8')

def patch_panel(data: bytes, panel_path: Path) -> bytes:
    if hashlib.sha256(data).hexdigest() != HOST_HASH:
        raise ValueError('Unsupported VECreator.dll; panel patch requires exact local 6.0.0.11707 build')
    stored, unpacked = struct.unpack_from('>II', data, RESOURCE_OFFSET)
    source = zlib.decompress(data[RESOURCE_OFFSET+8:RESOURCE_OFFSET+4+stored])
    if len(source) != unpacked or b'VideoMotionBlurViewModel' not in source:
        raise ValueError('Motion blur resource verification failed')
    replacement = augment_native_source(source, panel_path)
    compressed = zlib.compress(replacement, 9)
    packed = struct.pack('>I', len(replacement)) + compressed
    if len(packed) > stored:
        raise ValueError(f'Augmented native panel exceeds verified resource slot ({len(packed)} > {stored})')
    result = bytearray(data)
    result[RESOURCE_OFFSET:RESOURCE_OFFSET+4+stored] = struct.pack('>I', len(packed)) + packed + bytes(stored-len(packed))
    # Keep the vendor's original QML active and invalidate only its stale disk cache.
    if data[CACHE_NAME_OFFSET:CACHE_NAME_OFFSET+len(CACHE_NAME)] != CACHE_NAME:
        raise ValueError('Compiled QML resource URL mismatch')
    result[CACHE_NAME_OFFSET:CACHE_NAME_OFFSET+len(CACHE_NAME)] = 'VideoMotionBlurVie_.qml'.encode('utf-16-le')
    if data[RESOURCE_NODE_OFFSET:RESOURCE_NODE_OFFSET+22] != RESOURCE_NODE:
        raise ValueError('Motion blur resource node mismatch')
    struct.pack_into('>Q', result, RESOURCE_TIMESTAMP_OFFSET, resource_timestamp(replacement))
    return bytes(result)

"""Version-locked, reversible PE import/call-site patch. Python stdlib only."""
from __future__ import annotations
import argparse
from datetime import datetime
import hashlib
import json
from pathlib import Path
import shutil
import struct
import sys
from panel_patch import patch_panel, HOST_HASH

REPO = Path(__file__).resolve().parent.parent
DEFAULT_EXE = Path.home() / 'AppData/Local/JianyingPro/Apps/6.0.0.11707/JianyingPro.exe'
ORIGINAL_HASH = '283de140ec0eb974e640b586c212eab816733153015646cf77ba44a04550b999'
SITES = [(0xf49506, bytes.fromhex('e885a24b00')), (0x13e618a, bytes.fromhex('e801d60100'))]

def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()

def align(n: int, alignment: int) -> int:
    return (n + alignment - 1) // alignment * alignment

class PE:
    def __init__(self, data: bytes):
        self.data = bytearray(data)
        if data[:2] != b'MZ':
            raise ValueError('Not a PE file')
        self.nt = struct.unpack_from('<I', data, 60)[0]
        if data[self.nt:self.nt+4] != b'PE\0\0':
            raise ValueError('Invalid PE signature')
        self.count = struct.unpack_from('<H', data, self.nt+6)[0]
        self.opt = self.nt+24
        if struct.unpack_from('<H', data, self.opt)[0] != 0x20b:
            raise ValueError('Only PE32+ is supported')
        self.table = self.opt+struct.unpack_from('<H', data, self.nt+20)[0]
        self.sa, self.fa = struct.unpack_from('<II', data, self.opt+32)
        self.sections = []
        for i in range(self.count):
            h = self.table+i*40
            name, size, rva, raw_size, raw = struct.unpack_from('<8sIIII', data, h)
            self.sections.append((name, size, rva, raw_size, raw))

    def offset(self, rva: int) -> int:
        for _, size, start, raw_size, raw in self.sections:
            if start <= rva < start+max(size, raw_size):
                return raw+rva-start
        raise ValueError(f'RVA outside sections: {rva:x}')

def patch(data: bytes) -> bytes:
    if digest(data) != ORIGINAL_HASH:
        raise ValueError('Unsupported or already modified videoeditor.dll; SHA-256 does not match 6.0.0.11707')
    pe = PE(data)
    header = pe.table+pe.count*40
    if header+40 > min(s[4] for s in pe.sections):
        raise ValueError('No section header space')
    rva = align(max(s[2]+max(s[1],s[3]) for s in pe.sections), pe.sa)
    raw = align(len(data), pe.fa)
    import_rva = struct.unpack_from('<I', data, pe.opt+112+8)[0]
    off = pe.offset(import_rva)
    descriptors = bytearray()
    while data[off:off+20] != bytes(20):
        descriptors.extend(data[off:off+20]); off += 20
    new_descriptor = len(descriptors)
    payload = descriptors+bytes(40)
    def add(value: bytes, alignment=1) -> int:
        payload.extend(bytes(align(len(payload), alignment)-len(payload)))
        at = len(payload); payload.extend(value); return at
    dll = add(b'JianyingBlurBridge.dll\0')
    function = add(b'\0\0Bridge\0', 2)
    lookup = add(struct.pack('<QQ', rva+function, 0), 8)
    iat = add(struct.pack('<QQ', rva+function, 0), 8)
    struct.pack_into('<5I', payload, new_descriptor, rva+lookup, 0, 0, rva+dll, rva+iat)
    for variant, (site, expected) in enumerate(SITES):
        if data[pe.offset(site):pe.offset(site)+5] != expected:
            raise ValueError('Call-site mismatch')
        # Leaf thunk: RCX = caller RBP, EDX = variant, tail jump via imported IAT.
        stub = add(b'\x48\x89\xe9\xba'+struct.pack('<I',variant)+b'\xff\x25'+bytes(4), 16)
        struct.pack_into('<i', payload, stub+10, iat-(stub+14))
        call = b'\xe8'+struct.pack('<i', rva+stub-(site+5))
        at = pe.offset(site); pe.data[at:at+5] = call
    pe.data.extend(bytes(raw-len(pe.data)))
    pe.data.extend(payload)
    size = align(len(payload), pe.fa)
    pe.data.extend(bytes(size-len(payload)))
    struct.pack_into('<8sIIIIIIHHI', pe.data, header, b'.blrp\0\0\0', len(payload),rva,size,raw,0,0,0,0,0xe0000060)
    struct.pack_into('<H', pe.data, pe.nt+6, pe.count+1)
    struct.pack_into('<I', pe.data, pe.opt+56, align(rva+len(payload),pe.sa))
    struct.pack_into('<II', pe.data, pe.opt+120, rva, new_descriptor+40)
    # Existing IAT entries remain valid; the appended import has its own IAT.
    struct.pack_into('<I', pe.data, pe.opt+64, 0)
    return bytes(pe.data)

def ensure_closed(exe: Path) -> None:
    if sys.platform != 'win32':
        return
    import subprocess
    result = subprocess.run(['tasklist', '/FI', 'IMAGENAME eq JianyingPro.exe', '/FO', 'CSV', '/NH'],
        capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW)
    if b'jianyingpro.exe' in result.stdout.lower():
        raise RuntimeError('Close JianyingPro before installing or restoring')

def deployment_files() -> dict[str, bytes]:
    files = {'JianyingBlurBridge.dll': (REPO/'build/JianyingBlurBridge.dll').read_bytes(),
             'blur_bridge/worker.py': (REPO/'scripts/worker.py').read_bytes()}
    files.update({f'blur_bridge/{p.name}': p.read_bytes() for p in (REPO/'ui').glob('*.qml')})
    return files

def prepare_update(exe: Path) -> tuple[dict, dict[str, bytes]]:
    """Validate the installation and immutable backups before preparing any replacement."""
    directory = exe.resolve(strict=True).parent
    m = json.loads((directory/'blur_patch_manifest.json').read_text(encoding='utf-8'))
    backup = Path(m['backup'])
    for name, value in m['original_sha256'].items():
        if digest((backup/name).read_bytes()) != value:
            raise RuntimeError(f'Backup integrity mismatch: {name}')
        expected = m['patched_sha256'] if name == 'videoeditor.dll' else m['panel_sha256'] if name == 'VECreator.dll' else value
        if digest((directory/name).read_bytes()) != expected:
            raise RuntimeError(f'Installed binary changed: {name}')
    for name, value in m['deployed_sha256'].items():
        if digest((directory/name).read_bytes()) != value:
            raise RuntimeError(f'Installed bridge file changed: {name}')
    files = dict(deployment_files())
    files['VECreator.dll'] = patch_panel((backup/'VECreator.dll').read_bytes(),directory/'blur_bridge/BlurPanel.qml')
    for name in files.keys() - m['deployed_sha256'].keys() - {'VECreator.dll'}:
        if (directory/name).exists():
            raise FileExistsError(f'Refusing to overwrite unmanaged file: {name}')
    return m, files

def update(exe: Path) -> None:
    ensure_closed(exe)
    directory = exe.resolve(strict=True).parent
    m, files = prepare_update(exe)
    manifest = directory/'blur_patch_manifest.json'
    # Preserve the previous patched installation separately from the original backup.
    recovery = Path(m['backup'])/'updates'/datetime.now().strftime('%Y%m%d-%H%M%S-%f')
    recovery.mkdir(parents=True,exist_ok=False)
    shutil.copy2(manifest,recovery/manifest.name)
    previous = []
    created = []
    staged = []
    replaced = []
    try:
        for name, value in files.items():
            target=directory/name
            if target.exists():
                copy=recovery/name; copy.parent.mkdir(parents=True,exist_ok=True)
                shutil.copy2(target,copy)
                if digest(copy.read_bytes()) != digest(target.read_bytes()):
                    raise RuntimeError(f'Update backup verification failed: {name}')
                previous.append(name)
            else:
                created.append(name)
            target.parent.mkdir(parents=True,exist_ok=True)
            stage=target.with_name(target.name+'.blur-new')
            stage.write_bytes(value); staged.append(stage)
            if digest(stage.read_bytes()) != digest(value):
                raise RuntimeError(f'Staging verification failed: {name}')
        ensure_closed(exe)
        for name in files:
            target=directory/name
            target.with_name(target.name+'.blur-new').replace(target)
            replaced.append(name)
        m['panel_sha256']=digest(files['VECreator.dll'])
        m['deployed_sha256']={k:digest(v) for k,v in files.items() if k!='VECreator.dll'}
        stage=manifest.with_suffix('.json.blur-new');staged.append(stage)
        stage.write_text(json.dumps(m,indent=2),encoding='utf-8');stage.replace(manifest)
    except Exception:
        for name in replaced:
            if name in previous: shutil.copy2(recovery/name,directory/name)
            else: (directory/name).unlink(missing_ok=True)
        shutil.copy2(recovery/manifest.name,manifest)
        raise
    finally:
        for stage in staged: stage.unlink(missing_ok=True)
    print(f'Updated. Original backup and blur_config.ini preserved. Previous patch: {recovery}')

def install(exe: Path) -> None:
    exe = exe.resolve(strict=True)
    directory = exe.parent
    dll = directory / 'videoeditor.dll'
    ui_dll = directory / 'VECreator.dll'
    manifest = directory / 'blur_patch_manifest.json'
    if manifest.exists():
        m = json.loads(manifest.read_text(encoding='utf-8'))
        if digest(dll.read_bytes()) == m['patched_sha256'] and digest(ui_dll.read_bytes()) == m.get('panel_sha256'):
            print('Already installed; existing configuration and backup preserved'); return
        raise RuntimeError('Manifest exists but DLL changed; inspect before reinstalling')
    ensure_closed(exe)
    patched = patch(dll.read_bytes())
    patched_ui = patch_panel(ui_dll.read_bytes(),directory/'blur_bridge/BlurPanel.qml')
    bridge = REPO / 'build/JianyingBlurBridge.dll'
    if not bridge.is_file():
        raise FileNotFoundError('Run scripts/build.ps1 first')
    backup = directory / 'blur_patch_backup' / datetime.now().strftime('%Y%m%d-%H%M%S')
    backup.mkdir(parents=True, exist_ok=False)
    hashes = {}
    for source in (exe, dll, ui_dll):
        shutil.copy2(source, backup/source.name)
        hashes[source.name] = digest(source.read_bytes())
        if digest((backup/source.name).read_bytes()) != hashes[source.name]:
            raise RuntimeError('Backup verification failed')
    deployed = deployment_files()
    for name in deployed:
        if (directory/name).exists():
            raise FileExistsError(f'Refusing to overwrite pre-existing bridge file: {name}')
    config = directory/'blur_config.ini'
    created_config = not config.exists()
    manifest_data = {'schema':1,'backup':str(backup),'original_sha256':hashes,
        'patched_sha256':digest(patched),'panel_sha256':digest(patched_ui),'deployed_sha256':{k:digest(v) for k,v in deployed.items()},
        'created_config':created_config}
    # Write the recovery manifest before touching the original DLL.
    manifest.write_text(json.dumps(manifest_data,indent=2),encoding='utf-8')
    try:
        for name, value in deployed.items():
            target=directory/name; target.parent.mkdir(parents=True,exist_ok=True); target.write_bytes(value)
        if created_config:
            text=(REPO/'blur_config.ini').read_text(encoding='utf-8').replace('C:/Python313/python.exe',Path(sys.executable).as_posix())
            config.write_text(text,encoding='utf-8')
        staged=directory/'videoeditor.dll.blur-new'; staged.write_bytes(patched); staged.replace(dll)
        staged=directory/'VECreator.dll.blur-new'; staged.write_bytes(patched_ui); staged.replace(ui_dll)
    except Exception:
        shutil.copy2(backup/'videoeditor.dll',dll)
        shutil.copy2(backup/'VECreator.dll',ui_dll)
        raise
    print(f'Installed. EXE and DLL backups: {backup}')

def update_worker(exe: Path) -> None:
    """Atomically update the Python worker while Jianying keeps running.

    Python reads this file once when starting a task. The current task keeps its
    loaded code; subsequent tasks read the replacement after the atomic rename.
    """
    directory = exe.resolve(strict=True).parent
    m, files = prepare_update(exe)
    manifest = directory/'blur_patch_manifest.json'
    name = 'blur_bridge/worker.py'
    target = directory/name
    recovery = Path(m['backup'])/'updates'/datetime.now().strftime('%Y%m%d-%H%M%S-%f')
    recovery.mkdir(parents=True,exist_ok=False)
    saved = recovery/'worker.py'
    shutil.copy2(target,saved)
    assert digest(saved.read_bytes()) == m['deployed_sha256'][name]
    staged = target.with_name(target.name+'.blur-new')
    manifest_stage = manifest.with_suffix('.json.blur-new')
    value = files[name]
    try:
        staged.write_bytes(value)
        if digest(staged.read_bytes()) != digest(value):
            raise RuntimeError('Worker staging verification failed')
        staged.replace(target)
        m['deployed_sha256'][name] = digest(value)
        manifest_stage.write_text(json.dumps(m,indent=2),encoding='utf-8')
        manifest_stage.replace(manifest)
    except Exception:
        shutil.copy2(saved,target)
        raise
    finally:
        for pending in (staged,manifest_stage): pending.unlink(missing_ok=True)
    print(f'Worker updated. Running tasks keep their loaded code; new tasks use the update. Previous worker: {recovery}')


def restore(exe: Path) -> None:
    directory=exe.resolve().parent
    manifest=directory/'blur_patch_manifest.json'
    m=json.loads(manifest.read_text(encoding='utf-8'))
    backup=Path(m['backup'])
    ensure_closed(exe)
    for name,value in m['original_sha256'].items():
        if digest((backup/name).read_bytes()) != value:
            raise RuntimeError(f'Backup integrity mismatch: {name}')
        current=digest((directory/name).read_bytes())
        expected=m['patched_sha256'] if name=='videoeditor.dll' else m.get('panel_sha256',value) if name=='VECreator.dll' else value
        if current not in (value, expected):
            raise RuntimeError(f'{name} changed after installation; refusing to overwrite')
    shutil.copy2(backup/'videoeditor.dll',directory/'videoeditor.dll')
    if 'VECreator.dll' in m['original_sha256']:
        shutil.copy2(backup/'VECreator.dll',directory/'VECreator.dll')
    for name,value in m['deployed_sha256'].items():
        p=directory/name
        if p.is_file() and digest(p.read_bytes())==value:
            p.unlink()
    # Keep user configuration and all backups for future reinstalls.
    manifest.rename(directory/f'blur_patch_restored_{datetime.now():%Y%m%d-%H%M%S}.json')
    print('Original DLLs restored. Original EXE was never modified. Configuration and backups preserved.')

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action',choices=['inspect','install','prepare-update','update','update-worker','restore'])
    parser.add_argument('--exe',type=Path,default=DEFAULT_EXE)
    args=parser.parse_args()
    if args.action=='inspect':
        data=(args.exe.parent/'videoeditor.dll').read_bytes()
        print(json.dumps({'exe':str(args.exe),'dll_sha256':digest(data),'supported':digest(data)==ORIGINAL_HASH},indent=2))
    elif args.action=='install': install(args.exe)
    elif args.action=='prepare-update':
        m,files=prepare_update(args.exe)
        target=REPO/'build/prepared-update';target.mkdir(parents=True,exist_ok=True)
        for name,data in files.items():
            p=target/name;p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes(data)
        print(json.dumps({'prepared':str(target),'sha256':{k:digest(v) for k,v in files.items()}},indent=2))
    elif args.action=='update': update(args.exe)
    elif args.action=='update-worker': update_worker(args.exe)
    else: restore(args.exe)

"""Load the custom controls with the exact installed Qt runtime in an isolated process.

This creates no Jianying process or editor window and does not touch user projects.
"""
import ctypes as C
import os
from pathlib import Path
import shutil
import sys
import time

repo = Path(__file__).resolve().parents[1]
runtime = Path.home() / 'AppData/Local/JianyingPro/Apps/6.0.0.11707'
host_mode = '--host' in sys.argv
work = repo / ('build/qml-validation-host' if host_mode else 'build/qml-validation')
ui = work / 'blur_bridge'
ui.mkdir(parents=True, exist_ok=True)
for source in (repo/'ui').glob('*.qml'):
    shutil.copy2(source,ui/source.name)
mock_root = work/'mock-imports'
if host_mode:
    modules = {
        'FusionUI': {}, 'GeneralBiz': {}, 'GeneralBizUI': {},
        'FunctionPanel': {'PanelSettingsGroup': '''import QtQuick
Item {
    property int dataHeight: 0
    property int dataY: 38
    property string title: ""
    property bool useReset: false
    property bool useCheck: true
    property bool useKeyFrame: true
    property bool alignKeyFrame: false
    property bool limitSummaryWidth: false
    property bool useSummary: false
    property string summary: ""
    property bool checked: true
    property bool isMix: false
    property bool useHelp: false
    property string helpHint: ""
    signal checkBtnClicked()
    signal resetBtnClicked()
    property bool collapsed: false
    height: collapsed ? dataY - 16 : dataY + dataHeight
}'''},
        'VECreator': {
            'VECConstKeys': '''import QtQuick
QtObject { enum CheckState { CheckBoxOn = 0, CheckBoxOff = 1, CheckBoxMix = 2 } }''',
            'VideoMotionBlurViewModel': '''import QtQuick
QtObject {
    id: model
    property bool isVisible: true
    property int selectedIndex: 0
    property var clips: [false, false]
    property int enableCalls: 0
    property QtObject algState: QtObject {
        property int enabled: model.clips[model.selectedIndex] ? VECConstKeys.CheckBoxOn : VECConstKeys.CheckBoxOff
        property string summary: ""
    }
    property QtObject motionBlurValue: QtObject {
        property real curValueUI: 0
        property real minSliderValueUI: 0
        property real maxSliderValueUI: 100
    }
    function onValueChanged(slider, value, shift, record, action) { slider.curValueUI = value }
    function updateMotionBlurTimesIndex(index) {
        if (index !== 1) throw new Error("Invalid preprocessing mode")
    }
    function updateMotionBlurEnable(value) {
        var updated = clips.slice()
        updated[selectedIndex] = value
        clips = updated
        enableCalls++
    }
}'''}
    }
    modules['Purchase']={}
    modules['FusionUI']={
        'ParamSettingSliderViewEx':'import QtQuick\nItem { property var sliderHandleViewModel; property var commonSliderInfo; property int decimals; property int throttleInterval; property var sliderType }',
        'PanelLabel':'import QtQuick\nItem { property string text: "" }',
        'VEComboBox':'import QtQuick\nItem { property var items: []; property var itemToolTips: []; property int selectedIndex: -1; property bool isMix: false; property int popUpClosePolicy: 0; signal selectIndexChanged(); function closePopup() {} }',
        'VESpinBoxSlider':'pragma Singleton\nimport QtQuick\nQtObject { enum SliderType { Normal = 0 } }',
        'i18n':'pragma Singleton\nimport QtQuick\nQtObject { function tr(value) { return value } }',
        'CAPCUT':'pragma Singleton\nimport QtQuick\nQtObject { property bool enabled: false }',
    }
    modules['VECreator']['VECContext']='pragma Singleton\nimport QtQuick\nQtObject { function copywritingABTest() { return false } }'
    for module,components in modules.items():
        if not components: components={'MockMarker':'import QtQuick\nQtObject {}'}
        directory=mock_root/module;directory.mkdir(parents=True,exist_ok=True)
        entries=[f'module {module}']
        for name,source in components.items():
            (directory/f'{name}.qml').write_text(source,encoding='utf-8')
            entries.append((f'singleton {name} 1.0 {name}.qml' if name in ('i18n','CAPCUT','VECContext') else f'{name} 1.0 {name}.qml'))
        (directory/'qmldir').write_text('\n'.join(entries)+'\n',encoding='utf-8')
    # Register the actual patched resource tables, without loading editor code.
    sys.path.insert(0,str(repo/'scripts'))
    import panel_patch
    runtime_manifest=runtime/'blur_patch_manifest.json'
    import json
    backup=Path(json.loads(runtime_manifest.read_text())['backup'])
    resource_data=bytearray(panel_patch.patch_panel((backup/'VECreator.dll').read_bytes(),ui/'BlurPanel.qml'))
shutil.copy2(repo/'blur_config.ini',work/'blur_config.ini')
(work/'blur_status.ini').write_text('[task]\nphase=running\nprogress=37.5\nmode=clip\n',encoding='utf-8')
os.environ['QT_PLUGIN_PATH'] = str(runtime/'plugins')
os.environ['QML2_IMPORT_PATH'] = str(runtime)
os.environ['PATH'] = str(runtime) + os.pathsep + os.environ['PATH']
search = os.add_dll_directory(str(runtime))
core = C.CDLL(str(runtime/'Qt6Core.dll'))
gui = C.CDLL(str(runtime/'Qt6Gui.dll'))
qml = C.CDLL(str(runtime/'Qt6Qml.dll'))
preloaded = [C.CDLL(str(runtime/'QtQuick/qtquick2plugin.dll'))]

def call(lib, name, restype, types, *args):
    func = getattr(lib,name)
    func.restype,func.argtypes=restype,types
    return func(*args)

def qstring(text):
    result=C.create_string_buffer(32)
    raw=C.create_unicode_buffer(text)
    call(core,'??0QString@@QEAA@PEBVQChar@@_J@Z',None,[C.c_void_p,C.c_void_p,C.c_ssize_t],result,raw,len(text))
    return result

def textof(ptr):
    words=C.cast(ptr,C.POINTER(C.c_void_p))
    return C.wstring_at(words[1],words[2]) if words[1] and words[2] else ''

messages=[]
@C.CFUNCTYPE(None,C.c_int,C.c_void_p,C.c_void_p)
def message(kind,context,string):
    text=textof(string)
    messages.append((kind,text))
    print(f'Qt[{kind}] {text}',flush=True)

call(core,'?qInstallMessageHandler@@YAP6AXW4QtMsgType@@AEBVQMessageLogContext@@AEBVQString@@@ZP6AX012@Z@Z',C.c_void_p,[C.c_void_p],message)
argc=C.c_int(1)
argv=(C.c_char_p*2)(b'blur-qml-validation',None)
application=C.create_string_buffer(8192)
call(gui,'??0QGuiApplication@@QEAA@AEAHPEAPEADH@Z',None,[C.c_void_p,C.c_void_p,C.c_void_p,C.c_int],application,C.byref(argc),argv,0)
engine=C.create_string_buffer(8192)
call(qml,'??0QQmlEngine@@QEAA@PEAVQObject@@@Z',None,[C.c_void_p,C.c_void_p],engine,None)
for path in (runtime,runtime/'Qt'):
    call(qml,'?addImportPath@QQmlEngine@@QEAAXAEBVQString@@@Z',None,[C.c_void_p,C.c_void_p],engine,qstring(path.as_posix()))
if host_mode:
    call(qml,'?addImportPath@QQmlEngine@@QEAAXAEBVQString@@@Z',None,[C.c_void_p,C.c_void_p],engine,qstring(mock_root.as_posix()))
    resource_buffer=(C.c_ubyte*len(resource_data)).from_buffer(resource_data)
    resource_address=C.addressof(resource_buffer)
    ok=call(core,'?qRegisterResourceData@@YA_NHPEBE00@Z',C.c_bool,
            [C.c_int,C.c_void_p,C.c_void_p,C.c_void_p],3,
            resource_address+0x6ea4a20,resource_address+0x6e9b600,resource_address+0x69af600)
    if not ok: raise RuntimeError('Cannot register patched QML resources')
fixture=ui/'Validation.qml'
fixture.write_text('''import QtQuick
Item {
    id: fixture
    width: 440; height: 1600
    property bool nativeEnabled: false
    property int enableCalls: 0
    BlurCheckBox { id: contrastCheck; text: "测试白色文字"; visible: false }
    QtObject {
        id: model
        property QtObject motionBlurValue: QtObject {
            property real curValueUI: 0
            property real minSliderValueUI: 0
            property real maxSliderValueUI: 100
        }
        function onValueChanged(slider, value, shift, record, action) {
            if (!record || value <= 0) throw new Error("Invalid nativeGroup slider request")
            slider.curValueUI = value
        }
        function updateMotionBlurTimesIndex(index) {
            if (index !== 1) throw new Error("Offline preprocessing mode missing")
            // Simulate synchronous state changes between setters.
            fixture.nativeEnabled = true
        }
        function updateMotionBlurEnable(value) {
            fixture.enableCalls++
            fixture.nativeEnabled = value
        }
    }
    BlurPanel { id: panel; width: 440; nativeModel: model; hostRevision: 3; taskEnabled: fixture.nativeEnabled }
    Component.onCompleted: {
        if (contrastCheck.contentItem.color.toString() !== "#ffffff")
            throw new Error("Checkbox text must be white")
        panel.advanced = true
        panel.resetDefaults()
        if (!(panel.implicitHeight > 300) || !(panel.contentItem !== null))
            throw new Error("Independent Blur card has no visible measured height")
        panel.setTaskEnabled(true)
        if (!nativeEnabled || enableCalls !== 1) throw new Error("Enable request lost")
        panel.setTaskEnabled(false)
        if (nativeEnabled || enableCalls !== 2) throw new Error("Disable request lost")
        panel.loading = false
        panel.selectMode("full")
        if (!nativeEnabled || enableCalls !== 3) throw new Error("Choosing a scope must enable the clip")
        panel.selectMode("clip")
        if (nativeEnabled || enableCalls !== 4) throw new Error("Changing scope must submit a fresh task")
    }
    Timer {
        interval: 250; running: true
        onTriggered: {
            if (panel.taskStatus.progress !== 37.5) throw new Error("Status INI not read")
            console.log("BLUR_STATUS_INITIAL")
        }
    }
    Timer {
        interval: 650; running: true
        onTriggered: {
            panel.refreshStatus()
            if (panel.taskStatus.progress !== 82) throw new Error("Live status not refreshed")
            console.log("BLUR_PANEL_CREATED")
        }
    }
    Timer {
        interval: 1750; running: true
        onTriggered: {
            if (!fixture.nativeEnabled || fixture.enableCalls !== 5)
                throw new Error("Scope change was not re-enabled after reset")
            console.log("BLUR_REAPPLY_DONE")
        }
    }
    Timer {
        interval: 2300; running: true
        onTriggered: {
            if (panel.selectedMode !== "full")
                throw new Error("External automatic mode change was not reloaded")
            console.log("BLUR_SYNC_DONE")
        }
    }
    Timer {
        interval: 2500; running: true
        onTriggered: {
            if (panel.activeEngine !== "blur" || !fixture.nativeEnabled) throw new Error("Blur was not active before parameter edit")
            panel.cfgAmount(0.80)
            if (fixture.nativeEnabled !== true || fixture.enableCalls !== 5) throw new Error("Parameter edit was not debounced")
        }
    }
    Timer {
        interval: 2950; running: true
        onTriggered: {
            if (fixture.nativeEnabled !== true || fixture.enableCalls !== 5) throw new Error("3-second idle timer fired too early")
            panel.cfgAmount(0.85)
        }
    }
    Timer {
        interval: 5600; running: true
        onTriggered: {
            if (fixture.nativeEnabled !== true || fixture.enableCalls !== 5) throw new Error("Second edit did not restart the 3-second timer")
        }
    }
    Timer {
        interval: 7500; running: true
        onTriggered: {
            if (!fixture.nativeEnabled || fixture.enableCalls !== 7) throw new Error("Idle parameters did not restart Blur")
            console.log("BLUR_PARAM_REAPPLY_DONE")
        }
    }
}
''',encoding='utf-8')
if host_mode:
    # The loader sees the exact QRC URL used by Jianying and the real patched host.
    fixture.write_text('''import QtQuick
Item {
    id: fixture
    width: 440; height: 1600
    property var nativeRoot: null
    Loader { id: hostLoader; width: 440; source: "qrc:/FunctionPanel/video/screen/VideoMotionBlurView.qml" }
    BlurPanel { id: disconnected; taskEnabled: true; visible: false }
    Timer {
        interval: 150; running: true
        onTriggered: {
            var host = hostLoader.item
            if (!host || !host.viewModel || host.clip !== false) throw new Error("Native root with independent clipping override was not loaded")
            var model = host.viewModel
            host.checked = Qt.binding(function() { return model.clips[model.selectedIndex] })
            host.isMix = false
            fixture.nativeRoot = host
            var extra = null
            for (var i = 0; i < host.children.length; i++) {
                var child = host.children[i]
                if ("item" in child && "source" in child) extra = child
            }
            if (!extra || !(extra.height > 300)) throw new Error("Original root and separately clipped Blur card were not loaded")
            var panel = extra.item
            if (!panel || !(panel.implicitHeight > 300)) throw new Error("Independent Blur card was not measured")
            if (panel.nativeModel !== model || !panel.nativeReady)
                throw new Error("Native model was not passed through the real host")
            if (disconnected.nativeReady) throw new Error("Disconnected interface must fail closed")
            if (panel.taskEnabled) throw new Error("Unmodified first clip should be off")
            panel.setTaskEnabled(true)
            if (!panel.taskEnabled || !model.clips[0]) throw new Error("Clip 0 enable failed")
            model.selectedIndex = 1
            if (panel.taskEnabled) throw new Error("Clip 0 state leaked into clip 1")
            panel.setTaskEnabled(true)
            panel.setTaskEnabled(false)
            if (panel.taskEnabled || !model.clips[0] || model.clips[1])
                throw new Error("Clip 1 disable changed the wrong clip")
            model.selectedIndex = 0
            if (!panel.taskEnabled) throw new Error("Clip 0 state was lost")
            panel.setTaskEnabled(false)
            if (panel.taskEnabled || model.clips[0] || model.enableCalls !== 4)
                throw new Error("Clip 0 disable failed")
            console.log("BLUR_PANEL_CREATED")
            host.collapsed = true
        }
    }
    Timer {
        interval: 1000; running: true
        onTriggered: {
            var host = fixture.nativeRoot
            var extra = null
            var controls = null
            for (var i = 0; i < host.children.length; i++) {
                if ("item" in host.children[i] && "source" in host.children[i]) extra = host.children[i]
                else if (host.children[i].children) controls = host.children[i]
            }
            if (!extra || extra.height < 300 || !controls || controls.visible || host.height > 40)
                throw new Error("Collapsing native controls hid the Blur card")
            console.log("BLUR_COLLAPSE_INDEPENDENT")
        }
    }
}''',encoding='utf-8')
url=C.create_string_buffer(32)
call(core,'??0QUrl@@QEAA@AEBVQString@@W4ParsingMode@0@@Z',None,[C.c_void_p,C.c_void_p,C.c_int],url,qstring(fixture.as_uri()),0)
component=C.create_string_buffer(8192)
call(qml,'??0QQmlComponent@@QEAA@PEAVQQmlEngine@@PEAVQObject@@@Z',None,[C.c_void_p,C.c_void_p,C.c_void_p],component,engine,None)
call(qml,'?loadUrl@QQmlComponent@@QEAAXAEBVQUrl@@W4CompilationMode@1@@Z',None,[C.c_void_p,C.c_void_p,C.c_int],component,url,0)
status=call(qml,'?status@QQmlComponent@@QEBA?AW4Status@1@XZ',C.c_int,[C.c_void_p],component)
print('component status:',status,flush=True)
if status!=1:
    errors=C.create_string_buffer(32)
    call(qml,'?errors@QQmlComponent@@QEBA?AV?$QList@VQQmlError@@@@XZ',C.c_void_p,[C.c_void_p,C.c_void_p],component,errors)
    words=C.cast(errors,C.POINTER(C.c_void_p))
    if words[1] and words[2]:
        for i in range(words[2]):
            string=C.create_string_buffer(32)
            call(qml,'?toString@QQmlError@@QEBA?AVQString@@XZ',C.c_void_p,[C.c_void_p,C.c_void_p],words[1]+i*8,string)
            print(textof(C.addressof(string)),flush=True)
    sys.exit(1)
obj=call(qml,'?create@QQmlComponent@@UEAAPEAVQObject@@PEAVQQmlContext@@@Z',C.c_void_p,[C.c_void_p,C.c_void_p],component,None)
for tick in range(420):
    if tick==20:
        staged=work/'status.tmp'
        staged.write_text('[task]\nphase=running\nprogress=82\nmode=clip\n',encoding='utf-8')
        staged.replace(work/'blur_status.ini')
    if not host_mode and tick==80:
        cfg_file=work/'blur_config.ini'
        cfg_text=cfg_file.read_text(encoding='utf-8').replace('processing_mode = clip','processing_mode = full').replace('processing_mode_auto = false','processing_mode_auto = true')
        cfg_file.write_text(cfg_text,encoding='utf-8')
        status_file=work/'blur_status.ini'
        status_file.write_text('[task]\nphase=running\nprogress=55\nmode=full\n',encoding='utf-8')
    call(core,'?processEvents@QCoreApplication@@SAXV?$QFlags@W4ProcessEventsFlag@QEventLoop@@@@@Z',None,[C.c_int],0)
    time.sleep(0.02)
if not obj or not any('BLUR_PANEL_CREATED' in t for _,t in messages):
    sys.exit(2)
if not host_mode and not any('BLUR_REAPPLY_DONE' in t for _,t in messages):
    sys.exit(4)
if not host_mode and not any('BLUR_SYNC_DONE' in t for _,t in messages):
    sys.exit(5)
if not host_mode and not any('BLUR_PARAM_REAPPLY_DONE' in t for _,t in messages):
    sys.exit(7)
if host_mode and not any('BLUR_COLLAPSE_INDEPENDENT' in t for _,t in messages):
    sys.exit(8)
if not host_mode:
    saved=(work/'blur_config.ini').read_text(encoding='utf-8')
    if 'processing_mode=full' not in saved or 'processing_mode_auto=true' not in saved:
        print('External worker mode was overwritten by the panel',flush=True)
        sys.exit(6)
if any(kind>=1 and 'file:' in text for kind,text in messages):
    sys.exit(3)
print('Patched QRC host and independent clip state passed with installed Qt.' if host_mode else
      'Panel, advanced controls, toggle requests and status INI passed with installed Qt.',flush=True)
# Exit without asking Python to tear down manually allocated C++ objects.
os._exit(0)

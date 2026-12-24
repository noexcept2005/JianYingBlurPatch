import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import Qt.labs.settings 1.1

Rectangle {
    id: panel
    implicitHeight: content.implicitHeight + 24
    radius: 8
    color: "#202329"
    border.width: 1
    border.color: "#465765"
    property bool taskEnabled: false
    property var nativeModel: null
    property int hostRevision: 0
    readonly property bool nativeReady: nativeModel !== null
    property string selectedMode: "clip"
    property string pendingMode: ""
    property string activeEngine: "native"
    property string nativeSummary: ""
    property bool requestedEnabled: false
    property var taskStatus: ({})
    property bool loading: true
    property string notice: "设置对下一次动态模糊任务生效。"
    property color muted: "#999ba3"
    property color ink: "#ededf0"
    property bool advanced: false
    property string configFile: decodeURIComponent(Qt.resolvedUrl("../blur_config.ini").toString().replace(/^file:\/\/\//, ""))
    property string statusFile: decodeURIComponent(Qt.resolvedUrl("../blur_status.ini").toString().replace(/^file:\/\/\//, ""))
    property string ownerFile: decodeURIComponent(Qt.resolvedUrl("../blur_owner.ini").toString().replace(/^file:\/\/\//, ""))
    property string actionFile: decodeURIComponent(Qt.resolvedUrl("../blur_action.ini").toString().replace(/^file:\/\/\//, ""))
    onTaskEnabledChanged: toggleCheck.stop()
    onNativeModelChanged: toggleCheck.stop()

    function claimBlur() {
        activeEngine = "blur"
        owner.engine = "blur"
        owner.sync()
    }
    function prepareNative() {
        activeEngine = "native"
        owner.engine = "native"
        owner.sync()
        requestedEnabled = false
        reapplyTask.stop()
        paramReapply.stop()
        notice = "已切换到剪映原生动态模糊。"
    }
    function setTaskEnabled(wanted) {
        // Capture the intent before native setters can change the live binding.
        if (wanted) {
            claimBlur()
            paramReapply.stop()
        }
        requestedEnabled = !!wanted
        if (!requestedEnabled) {
            reapplyTask.stop()
            paramReapply.stop()
        }
        try {
            if (!nativeReady) throw new Error("剪映接口未连接，请保存并重启剪映")
            if (requestedEnabled) {
                // A zero native amount may skip preprocessing completely.
                var slider = nativeModel.motionBlurValue
                if (slider && slider.curValueUI <= 0) {
                    var value = Math.max(slider.minSliderValueUI,
                                         Math.min(slider.maxSliderValueUI, 50))
                    nativeModel.onValueChanged(slider, value, false, true, "slider")
                }
                // Native two-pass mode schedules preprocessing; the bridge runs Blur once.
                nativeModel.updateMotionBlurTimesIndex(1)
            }
            nativeModel.updateMotionBlurEnable(requestedEnabled)
            notice = requestedEnabled ? "已请求启用，等待剪映提交渲染任务。" : "已请求关闭当前片段的 Blur。"
            actionTrace.action = requestedEnabled ? "enable" : "disable"
            actionTrace.taskBefore = taskEnabled
            actionTrace.taskAfter = nativeModel ? taskEnabled : false
            actionTrace.owner = activeEngine
            actionTrace.sync()
            console.info("Blur toggle requested:", requestedEnabled)
            toggleCheck.restart()
            if (!requestedEnabled) {
                restoreTrace.restart()
                restoreRetry.restart()
            }
        } catch (error) {
            notice = "开关调用失败：" + error.message
            console.error(notice)
        }
    }
    function selectMode(mode) {
        if (loading || !nativeReady) return
        var changed = selectedMode !== mode || activeEngine !== "blur"
        paramReapply.stop()
        selectedMode = mode
        pendingMode = mode
        // Selecting a scope also enables an unprocessed selected clip. The
        // marker is cleared because this is now a per-clip manual choice.
        cfg.processing_mode = mode
        cfg.processing_mode_auto = false
        cfg.sync()
        if (!taskEnabled) {
            notice = mode === "full" ? "已选择完整处理：将处理整份素材并对齐当前片段。" : "已选择片段处理：只处理当前片段对应的素材范围。"
            setTaskEnabled(true)
            return
        }
        if (!changed) {
            notice = mode === "full" ? "当前片段使用完整处理。" : "当前片段使用片段处理。"
            return
        }
        try {
            // Force Jianying to resubmit with the newly selected processing scope.
            reapplyTask.restart()
            requestedEnabled = true
            nativeModel.updateMotionBlurEnable(false)
            notice = "正在切换为" + (mode === "full" ? "完整处理" : "片段处理") + "并重新计算…"
        } catch (error) {
            reapplyTask.stop()
            notice = "切换处理范围失败：" + error.message
        }
    }
    function reapplyForParameters() {
        if (loading || !nativeReady) return
        if (activeEngine !== "blur" || (!taskEnabled && !requestedEnabled)) {
            notice = "参数已保存，将在下次启用 Blur 时生效。"
            return
        }
        try {
            reapplyTask.stop()
            requestedEnabled = true
            nativeModel.updateMotionBlurEnable(false)
            notice = "参数已更新，正在重新施加 Blur…"
            reapplyTask.restart()
        } catch (error) {
            reapplyTask.stop()
            notice = "重新施加 Blur 失败：" + error.message
        }
    }
    function refreshStatus() {
        taskReader.sync()
        taskStatus = {phase: taskReader.value("phase", ""),
                      progress: Number(taskReader.value("progress", 0)),
                      mode: taskReader.value("mode", ""),
                      message: taskReader.value("message", "")}
        // QSettings neither reloads changed properties nor safely merges them
        // on the next sync. Mirror the worker's automatic mode into memory so a
        // later slider edit cannot overwrite the worker's INI update.
        var reportedMode = taskStatus.mode
        if (reportedMode === "clip" || reportedMode === "full") {
            if (pendingMode !== "" && reportedMode === pendingMode) pendingMode = ""
            if (pendingMode === "") {
                if (reportedMode !== selectedMode) {
                    var promoted = reportedMode === "full"
                    selectedMode = reportedMode
                    cfg.processing_mode = reportedMode
                    cfg.processing_mode_auto = promoted
                } else if (cfg.processing_mode !== reportedMode) {
                    cfg.processing_mode = reportedMode
                    cfg.processing_mode_auto = false
                }
            }
        }
    }
    Timer {
        id: toggleCheck; interval: 1000
        onTriggered: {
            if (panel.taskEnabled !== panel.requestedEnabled)
                panel.notice = "剪映尚未接受" + (panel.requestedEnabled ? "启用" : "关闭") + "请求。请确认已选中支持的本地视频片段。"
        }
    }
    Timer {
        id: reapplyTask; interval: 1200
        onTriggered: { if (panel.requestedEnabled) panel.setTaskEnabled(true) }
    }
    Timer {
        id: paramReapply; interval: 3000
        onTriggered: panel.reapplyForParameters()
    }
    Timer {
        id: restoreTrace; interval: 1500
        onTriggered: {
            actionTrace.taskAfter = panel.taskEnabled
            actionTrace.owner = panel.activeEngine
            actionTrace.sync()
        }
    }
    Timer {
        id: restoreRetry; interval: 450
        onTriggered: {
            if (!panel.requestedEnabled && panel.taskEnabled && panel.nativeModel)
                panel.nativeModel.updateMotionBlurEnable(false)
        }
    }
    Timer { interval: 1000; running: panel.visible; repeat: true; triggeredOnStart: true; onTriggered: panel.refreshStatus() }

    Settings {
        id: cfg
        fileName: panel.configFile
        category: "blur"
        property string directory: "E:/Program Files (x86)/blur"
        property string config_path: ""
        property double amount: 1
        property int interpolated_fps: 240
        property string interpolation_method: "svp"
        property int quality: 16
        property string output_fps: "source"
        property string processing_mode: "clip"
        property bool processing_mode_auto: false
        property string weighting: "equal"
        property double gamma: 1
        property bool interpolate: true
        property bool deduplicate: true
        property bool gpu_decoding: true
        property bool gpu_interpolation: true
        property bool gpu_encoding: false
        property string encode_preset: "h264"
        property string svp_preset: "weak"
        property string rife_model: "rife-v4.26_ensembleFalse"
    }
    Settings { id: taskReader; fileName: panel.statusFile; category: "task" }
    Settings { id: owner; fileName: panel.ownerFile; category: "owner"; property string engine: "native" }
    Settings {
        id: actionTrace; fileName: panel.actionFile; category: "diagnostics"
        property string action: ""; property bool taskBefore: false; property bool taskAfter: false; property string owner: ""
    }
    function cfgAmount(value) {
        cfg.amount = value
        save()
    }
    function save() {
        if (loading) return
        cfg.sync()
        if (nativeReady && activeEngine === "blur" && (taskEnabled || requestedEnabled)) {
            // Slider drags and repeated field edits restart this timer. Only a
            // full three-second quiet period submits the new parameters.
            reapplyTask.stop()
            paramReapply.restart()
            notice = "已保存 · 3 秒内无新修改将自动重新施加 Blur。"
        } else {
            notice = "已保存 · 下次启用 Blur 时生效。"
        }
    }
    function resetDefaults() {
        cfg.amount = 1; cfg.interpolated_fps = 240; cfg.interpolation_method = "svp"
        cfg.quality = 16; cfg.output_fps = "source"; cfg.weighting = "equal"; cfg.gamma = 1
        cfg.interpolate = true; cfg.deduplicate = true; cfg.gpu_decoding = true
        cfg.gpu_interpolation = true; cfg.gpu_encoding = false; cfg.encode_preset = "h264"
        cfg.svp_preset = "weak"; cfg.rife_model = "rife-v4.26_ensembleFalse"
        save()
    }
    Component.onCompleted: {
        selectedMode = cfg.processing_mode === "full" ? "full" : "clip"
        activeEngine = owner.engine === "blur" ? "blur" : "native"
        loading = false
    }

    ColumnLayout {
        id: content
        anchors.fill: parent
        anchors.margins: 12
        spacing: 12

    Label {
        text: "BLUR  /  Blur 独立渲染"
        color: "#61d8ce"
        font.pixelSize: 12
        font.bold: true
        Layout.fillWidth: true
    }
    ColumnLayout {
        spacing: 2
        Layout.fillWidth: true
        Layout.topMargin: 2
        BlurRadioButton {
            objectName: "clipMode"
            text: "片段处理"
            enabled: panel.nativeReady
            checked: panel.selectedMode !== "full"
            Layout.fillWidth: true
            onClicked: panel.selectMode("clip")
        }
        Label {
            text: "只渲染剪映请求的原速素材窗口，并封装对应音频。默认选项。"
            color: panel.muted; font.pixelSize: 11; wrapMode: Text.Wrap
            leftPadding: 24; Layout.fillWidth: true
        }
        BlurRadioButton {
            objectName: "fullMode"
            text: "完整处理"
            enabled: panel.nativeReady
            checked: panel.selectedMode === "full"
            Layout.fillWidth: true
            Layout.topMargin: 4
            onClicked: panel.selectMode("full")
        }
        Label {
            text: "处理并缓存整份素材，再切出相同原速窗口和音频。片段延长或开头前移时自动切换。"
            color: panel.muted; font.pixelSize: 11; wrapMode: Text.Wrap
            leftPadding: 24; Layout.fillWidth: true
        }
    }
    BlurButton {
        objectName: "blurOff"
        visible: panel.nativeReady && panel.activeEngine === "blur" && (panel.taskEnabled || panel.requestedEnabled)
        text: "关闭当前片段的 Blur"
        Layout.fillWidth: true
        onClicked: panel.setTaskEnabled(false)
    }
    Label {
        text: !panel.nativeReady ? "剪映接口未连接，请保存并重启剪映。" :
              (panel.taskEnabled ? (panel.activeEngine === "blur" ? "当前片段：Blur 已启用" : "当前片段：原生动态模糊已启用")
                                 : "当前片段：动态模糊已关闭")
        color: panel.nativeReady ? panel.muted : "#ffb7ac"
        font.pixelSize: 11
        wrapMode: Text.Wrap
        Layout.fillWidth: true
    }
    Label {
        objectName: "taskStatusLabel"
        text: {
            var state = panel.taskStatus
            if (!state.phase) return "渲染状态：尚未收到 Blur 任务"
            var names = {starting:"正在启动", running:"正在渲染", completed:"已完成", cancelled:"已取消", error:"失败", timeout:"已超时"}
            return "最近的 Blur 任务：" + (names[state.phase] || state.phase)
                + " · " + (state.mode === "full" ? "完整处理" : "片段处理")
                + " · " + Math.round(state.progress || 0) + "%"
                + ((state.phase === "error" && state.message) ? "\n" + state.message : "")
        }
        color: panel.taskStatus.phase === "error" ? "#ffb7ac" : panel.ink
        font.pixelSize: 11; wrapMode: Text.Wrap; Layout.fillWidth: true
    }
    Rectangle {
        visible: !!panel.taskStatus.phase
        Layout.fillWidth: true; implicitHeight: 4; radius: 2; color: "#353941"
        Rectangle {
            width: parent.width * Math.max(0, Math.min(100, panel.taskStatus.progress || 0)) / 100
            height: parent.height; radius: 2; color: "#61d8ce"
        }
    }
    GridLayout {
        columns: 2
        columnSpacing: 12
        rowSpacing: 10
        Layout.fillWidth: true
        Label { text: "模糊量"; color: panel.ink }
        RowLayout {
            Layout.fillWidth: true
            Slider {
                id: amountSlider
                from: 0.05; to: 2; stepSize: 0.05
                value: cfg.amount
                Layout.fillWidth: true
                onMoved: { cfg.amount = Math.round(value * 100) / 100; panel.save() }
            }
            Label { text: cfg.amount.toFixed(2); color: panel.ink; Layout.preferredWidth: 36 }
        }
        Label { text: "插帧"; color: panel.ink }
        BlurCheckBox {
            checked: cfg.interpolate; text: "启用光流插帧"
            onToggled: { cfg.interpolate = checked; panel.save() }
        }
        Label { text: "插帧引擎"; color: panel.ink }
        BlurComboBox {
            model: ["SVP", "RIFE"]
            currentIndex: cfg.interpolation_method === "rife" ? 1 : 0
            enabled: cfg.interpolate
            Layout.fillWidth: true
            onActivated: { cfg.interpolation_method = currentIndex ? "rife" : "svp"; panel.save() }
        }
        Label { text: "插帧帧率"; color: panel.ink }
        BlurSpinBox {
            from: 60; to: 2400; stepSize: 60; editable: true
            value: cfg.interpolated_fps; enabled: cfg.interpolate
            Layout.fillWidth: true
            onValueModified: { cfg.interpolated_fps = value; panel.save() }
        }
        Label { text: "混合权重"; color: panel.ink }
        BlurComboBox {
            model: ["equal", "gaussian", "pyramid"]
            currentIndex: Math.max(0, model.indexOf(cfg.weighting))
            Layout.fillWidth: true
            onActivated: { cfg.weighting = currentText; panel.save() }
        }
        Label { text: "编码质量"; color: panel.ink }
        BlurSpinBox {
            from: 0; to: 51; value: cfg.quality; editable: true
            Layout.fillWidth: true
            onValueModified: { cfg.quality = value; panel.save() }
        }
    }
    Label {
        text: "输出帧率、分辨率和时长跟随素材，保持剪映时间线对齐。"
        color: panel.muted; font.pixelSize: 11
        wrapMode: Text.Wrap; Layout.fillWidth: true
    }
    BlurButton {
        text: panel.advanced ? "收起高级设置 ▴" : "高级设置 ▾"
        Layout.fillWidth: true
        onClicked: panel.advanced = !panel.advanced
    }
    GridLayout {
        visible: panel.advanced
        columns: 2; rowSpacing: 10; columnSpacing: 12
        Layout.fillWidth: true
        Label { text: "编码器"; color: panel.ink }
        BlurComboBox {
            model: ["h264", "h265"]
            currentIndex: Math.max(0, model.indexOf(cfg.encode_preset))
            Layout.fillWidth: true
            onActivated: { cfg.encode_preset = currentText; panel.save() }
        }
        Label { text: "Gamma"; color: panel.ink }
        BlurTextField {
            text: cfg.gamma.toString(); selectByMouse: true
            validator: DoubleValidator { bottom: 0.1; top: 5; decimals: 2; locale: "C" }
            Layout.fillWidth: true
            onEditingFinished: { if (acceptableInput) { cfg.gamma = Number(text); panel.save() } }
        }
        Label { text: "重复帧"; color: panel.ink }
        BlurCheckBox { text: "去重"; checked: cfg.deduplicate; onToggled: { cfg.deduplicate = checked; panel.save() } }
        Label { text: "GPU 加速"; color: panel.ink }
        ColumnLayout {
            BlurCheckBox { text: "解码"; checked: cfg.gpu_decoding; onToggled: { cfg.gpu_decoding = checked; panel.save() } }
            BlurCheckBox { text: "插帧"; checked: cfg.gpu_interpolation; onToggled: { cfg.gpu_interpolation = checked; panel.save() } }
            BlurCheckBox { text: "编码"; checked: cfg.gpu_encoding; onToggled: { cfg.gpu_encoding = checked; panel.save() } }
        }
        Label { text: "SVP 预设"; color: panel.ink; visible: cfg.interpolation_method === "svp" }
        BlurComboBox {
            visible: cfg.interpolation_method === "svp"
            model: ["weak", "film", "smooth", "animation", "default", "test"]
            currentIndex: Math.max(0, model.indexOf(cfg.svp_preset))
            Layout.fillWidth: true
            onActivated: { cfg.svp_preset = currentText; panel.save() }
        }
        Label { text: "RIFE 模型"; color: panel.ink; visible: cfg.interpolation_method === "rife" }
        BlurTextField {
            visible: cfg.interpolation_method === "rife"
            text: cfg.rife_model; selectByMouse: true; Layout.fillWidth: true
            onEditingFinished: { cfg.rife_model = text; panel.save() }
        }
        Label { text: "Blur 目录"; color: panel.ink }
        BlurTextField {
            text: cfg.directory; selectByMouse: true; Layout.fillWidth: true
            onEditingFinished: { cfg.directory = text.replace(/\\/g, "/"); panel.save() }
        }
        Label { text: "基础配置"; color: panel.ink }
        BlurTextField {
            text: cfg.config_path; placeholderText: "留空使用 Blur 默认配置"
            selectByMouse: true; Layout.fillWidth: true
            onEditingFinished: { cfg.config_path = text.replace(/\\/g, "/"); panel.save() }
        }
    }
    Label {
        text: panel.notice
        color: panel.muted; font.pixelSize: 11
        wrapMode: Text.Wrap; Layout.fillWidth: true
    }
}
}

# JianYingBlurPatch

保留本机剪映专业版原生动态模糊界面，同时在下方追加独立的 [f0e/blur](https://github.com/f0e/blur) 配置与处理区。

目前是本机适配的实验项目。只接受剪映 **6.0.0.11707** 的指定 DLL 哈希，不能直接用于其他版本。原生参考缓存、界面加载、开关与范围回归、独立 Blur 渲染、音视频封装、进度和取消已做验证；最终时间线画面仍应逐项实测。

## 文件布局

- `src/bridge.cpp`：原生任务桥接、进度回调、取消、超时和子进程清理。
- `scripts/worker.py`：读取 INI，按片段裁切，运行 Blur，管理完整处理缓存并检查输出。
- `scripts/patch.py`：安装、更新、完整性校验、备份和恢复。
- `scripts/panel_patch.py`：在内存中压缩/整理指定版本的原生面板，把外部 Blur 区挂到下方；仓库不保存厂商 QML。
- `ui/`：替换面板和深色控件；复选框、单选按钮文字为白色。
- `tests/`：补丁修改边界、更新回滚、配置、进度解析、Qt 加载与原生桥接验证。

仓库不包含剪映二进制、剪映原始 QML、Blur 二进制或用户素材。`local/`、`build/`、`.devtools/`、`.research/` 与日志、视频均被 Git 忽略。

## 构建和安装

需要 Windows x64、Python 3.10+、Visual Studio C++ x64 编译工具，以及已完成初始化的 Blur。默认路径：

```text
剪映：%LOCALAPPDATA%\JianyingPro\Apps\6.0.0.11707\JianyingPro.exe
Blur：E:\Program Files (x86)\blur
```

在仓库根目录运行：

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts/build.ps1
py -3 scripts/patch.py inspect
```

保存工程并退出剪映后安装：

```powershell
py -3 scripts/patch.py install
```

也可以通过 `--exe '完整路径\JianyingPro.exe'` 指定位置。安装前备份并校验原始 EXE、`videoeditor.dll`、`VECreator.dll`，保存在 EXE 同目录的 `blur_patch_backup/日期时间/`。EXE 本身不修改。

## 更新与恢复

更新保留用户 INI 和原始备份；另存上一版补丁供失败回滚。安装和更新均要求剪映已退出，不强制结束进程。

```powershell
# 剪映运行时也能先生成待审查的更新文件。
py -3 scripts/patch.py prepare-update
# 保存并退出剪映后执行。
py -3 scripts/patch.py update
# 只更新 Python worker：可热更新，已运行任务保留旧代码，下一次任务使用新代码。
py -3 scripts/patch.py update-worker
# 恢复原始 DLL，保留配置与备份。
py -3 scripts/patch.py restore
```

如果检测到 DLL、桥接文件或备份被其他程序修改，会拒绝覆盖。

更新面板宿主时，同时更新该 QResource 文件节点的时间戳，使 Qt 丢弃对应的旧磁盘缓存。仅替换 DLL 的压缩 QML 内容、保留资源时间戳，会让旧宿主继续运行，出现旧复选框残留、新开关接口未连接等问题。不会清空剪映其他缓存。

## 配置与使用

`blur_config.ini` 放在剪映 EXE 同目录。面板修改写入 `[blur]`，对下一次任务生效，当前是全局配置。已有缓存不会自动失效。

```ini
[bridge]
enabled=1
python=C:/Python313/python.exe
worker=blur_bridge/worker.py
timeout_seconds=7200

[blur]
directory=E:/Program Files (x86)/blur
config_path=
amount=1
interpolate=true
interpolation_method=svp
interpolated_fps=240
quality=16
processing_mode=clip
processing_mode_auto=false
```

完整默认配置见仓库的 `blur_config.ini`。路径使用 `/`，避免 QSettings 将反斜杠视为转义。`config_path` 为空时以 `%APPDATA%/blur/.blur-config.cfg` 为基础；面板提供的配置覆盖其中同名选项。桥接任务会关闭预览、变速与额外滤镜，并保持素材帧率、尺寸和时长。

每个任务使用独立的 Blur 应用配置副本，继承 GPU 等本机设置，并关闭该进程的更新检查和桌面通知。原有 `%APPDATA%/blur` 配置不修改。

本机 Blur CLI 测试中曾在启动阶段以 `0xC0000409` 退出。桥接 worker 只针对这个退出码、且尚未出现正进度时自动重试；不会将失败输出当作成功。可在 `[bridge]` 设置 `startup_retries=0..10`，默认 `10`。这属于对上游程序启动异常的恢复，未修复 Blur 内部崩溃原因。

## 片段处理与完整处理

补丁后的面板保留剪映原来的动态模糊开关、模糊程度、融合程度、方向、次数和重置控件，并在其下方追加带独立圆角边框、底色和间距的 Blur 卡片。供应商 `PanelSettingsGroup` 保持为 QRC 根类型，避免破坏其内联组件作用域。补丁仅在内存中关闭根裁剪、在折叠时隐藏原生参数控件，并让 Blur `Loader` 延伸到组外继续显示；外部 Blur 区域另有独立底色、圆角和边框。两者共用剪映当前片段的启用状态；使用原生控件时 `blur_owner.ini` 记录 `engine=native`，走剪映原生算法；点击下方“片段处理”或“完整处理”记录 `engine=blur` 并重新提交为 Blur 任务。Blur 区另有“关闭当前片段的 Blur”按钮。

当 Blur 正在启用或运行时，修改任何 Blur 参数都会先写入 INI 并启动一个 3 秒静默计时器；拖动滑块或连续修改多个输入会反复重置计时器。最后一次修改后连续 3 秒无操作，面板才向剪映提交“停用后重新启用”，用新参数重算当前片段。若未启用 Blur 或当前使用的是原生算法，参数只保存，等下次启用 Blur 时生效。

原生动态模糊仍由剪映提供，是否可用取决于本机版本和会员状态；Blur 区不依赖原生算法。`[bridge] enabled=0` 是诊断开关，会强制所有渲染调用走原生实现；正常双界面使用 `enabled=1`，由 `blur_owner.ini` 决定本次引擎。

- **片段处理（默认）**：worker 用剪映实际传入的渲染范围只裁出该范围并交给 Blur。输出的视频保持原帧率与原速，同时从源素材截取同一范围的音频，封装为剪映可读的缓存。
- **完整处理**：Blur 处理整份源素材，保存通过校验的完整结果到 EXE 同目录 `blur_cache/`，再从缓存切出同一原速范围并封装对应音频。配置或源文件改变会生成新的缓存键；缓存仅供本补丁使用，可删除以回收空间。
- **自动切换**：`blur_range_state.json` 记录同一素材实际渲染范围。片段向右延长，或向左把开头前移时，worker 自动将 `processing_mode` 写为 `full`、启动完整渲染并报告完整模式。缩短到已渲染的子区间、重试或移动片段保持片段处理。自动提升只针对该片段；之后选中未见过的片段恢复默认片段处理。用户手动选择处理方式会清除自动标记。

### 原生输出契约

为消除前几版“整片替换成开头几秒、变慢或停在第一帧”的问题，曾临时设置 `enabled=0`，让剪映在同一 `2560×1600 @60fps` 素材与片段上生成参考缓存，实测结果如下：

| 项目 | 原生参考缓存 | Blur 修正后的要求 |
|---|---|---|
| 视频 | H.264 Main、`yuv420p`、`2560×1600` | 同尺寸、H.264 Main、`yuv420p` |
| 帧率/时间刻度 | `60/1`，轨道时间刻度 `1/60` | 同帧率、轨道时间刻度 60 |
| 时长/帧数 | `11.000 s / 660 帧` | 输出相同原速渲染范围和帧数 |
| 音频 | AAC LC、44.1 kHz、双声道、约 11.006 s | 从源素材相同范围截音频并封装 AAC 44.1 kHz 双声道 |
| 画面映射 | 原素材约 `66.5–77.0 s` 对应输出 `0–10.5 s` | 原素材 `66.433–77.433 s` 对应输出 `0–11 s`，原速一一对应 |

剪映 **6.0.0.11707** 旧渲染对象中，第一组数值（示例 `66,433,333 µs` 起点、`11,000,000 µs` 时长）才是实际要渲染的原始素材窗口；第二组数值（示例60秒起点、5秒时长）是片段的另一层映射信息。此前把它误当输出时长并拉伸5秒内容，会生成错误的慢动作；只输出5秒原速视频又不符合剪映期望的11秒缓存，导致停在第一帧。现代入口的合成回归仍按整源兼容路径运行；本机剪映当前实际使用旧入口。

模式切换或范围变更能否立即触发剪映重新提交由剪映调度决定；Blur 区切换模式会请求停用后重新启用，自动提升会在剪映提交新范围任务时生效。临时原生探针缓存保存在工程的 `Resources/videoAlg` 中；完成回归后可关闭片段或由剪映自行清理。

面板分别显示剪映启用状态与最近一次真实桥接任务的状态。没有收到桥接调用时会明确显示“尚未收到 Blur 任务”。

`blur_status.ini` 是桥接器原子写入的状态，面板每秒读取；多任务时显示最近一次写入状态，不代表当前选中片段。剪映任务的原生进度回调仍单独传递。关闭片段开关是否取消已排队任务由剪映管理，桥接器响应剪映传入的取消回调。

错误详情记录在 EXE 同目录的 `blur_bridge.log`。失败时不发布半成品。`[bridge] enabled=0` 会强制调用原生实现，仅用于诊断或回归；完全卸载补丁请执行 `restore`。

Blur 的启动日志会打印 `Motion blurred to 60fps (100%)` 等配置百分比。这些文字不是任务进度；worker 只解析 `百分比 complete (当前帧/总帧)`、VapourSynth 的帧进度和 FFmpeg 进度行。渲染回调最多到 99%，只有输出发布、校验全部通过后才报告 100%。

## 验证

```powershell
py -3 -m unittest discover -s tests -v
py -3 tests/validate_qml.py
py -3 tests/validate_qml.py --host
powershell -NoProfile -ExecutionPolicy Bypass -File scripts/test-native.ps1
```

Qt 验证使用本机剪映自带的 Qt DLL，在隔离进程中加载面板并模拟接口，不打开剪映工程。原生测试生成无音轨的测试视频，通过本机 Blur 验证旧入口的实际片段范围与现代入口整源路径及取消；旧入口合成用例校验输出为目标 1.5 秒、90 帧。另用 12 秒合成素材验证片段模式、自动提升、完整缓存复用、音轨封装和输出帧数：实测片段模式输出 H.264 Main `1/60`、`4 秒 / 240 帧` 和 AAC LC 44.1 kHz 双声道；完整缓存切出 `4 秒 / 240 帧`。这些测试不替代真实工程中的最终逐帧检查。

模式规则测试不启动 Blur：`python -m unittest discover -s tests -v` 会覆盖默认片段、延长/前移自动提升、移动/缩短、完整缓存和配置迁移。`blur_status.ini` 的 `mode` 字段与面板日志用于判断最近任务实际走了哪条路径。

`--host` 注册实际补丁中的 QRC 资源表，并从剪映使用的原始资源 URL 加载混合面板；检查原生控件仍存在、外部 Blur Loader 挂在下方、接口模型可传递、两个片段的启用状态互不串扰，以及模拟折叠原生组后 Blur 卡片仍可见。隔离测试用轻量 mock 替代剪映的私有 UI 组件；实际运行使用剪映自带的组件和全局 i18n。开关状态由剪映当前片段的 ViewModel 提供，不写入全局 INI。原生面板与 Blur 区共用剪映的启用状态；Blur 输出采用与原生素材同一范围的音轨，实测片段模式生成 H.264 Main `1/60` + AAC 44.1 kHz 双声道，视频为精确目标帧数。原生缓存测量结果保存在被 Git 忽略的 `build/native-ref/`。

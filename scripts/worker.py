"""Blur CLI adapter. Stdout is a small line protocol consumed by bridge.cpp."""
from __future__ import annotations
import argparse
import configparser
from fractions import Fraction
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time

FLAGS = subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0

def probe(exe: Path, path: Path) -> dict:
    result = subprocess.run([str(exe), '-v', 'error', '-select_streams', 'v:0',
        '-show_entries', 'stream=width,height,avg_frame_rate,r_frame_rate,duration,nb_frames:format=duration',
        '-of', 'json', str(path)], capture_output=True, text=True, check=True, creationflags=FLAGS)
    data = json.loads(result.stdout)
    if not data.get('streams'):
        raise ValueError('No video stream')
    return data

def fps_of(data: dict) -> Fraction:
    stream = data['streams'][0]
    for key in ('avg_frame_rate', 'r_frame_rate'):
        try:
            rate = Fraction(stream[key])
            if rate > 0:
                return rate
        except (KeyError, ValueError, ZeroDivisionError):
            pass
    raise ValueError('Cannot determine source frame rate')

def duration_of(data: dict) -> float:
    return float(data['streams'][0].get('duration', data.get('format', {}).get('duration', 0)))

def resolve(base: Path, value: str) -> Path:
    path = Path(os.path.expandvars(value))
    return path if path.is_absolute() else base / path

def make_config(template: str, overrides: dict[str, str]) -> str:
    found = set()
    result = []
    for line in template.splitlines():
        key = line.split(':', 1)[0].strip().lower()
        if ':' in line and key in overrides:
            result.append(f'{key}: {overrides[key]}')
            found.add(key)
        else:
            result.append(line)
    result.extend(f'{key}: {value}' for key, value in overrides.items() if key not in found)
    return '\n'.join(result) + '\n'

def progress_value(line: str, frames: float) -> float | None:
    """Read render progress, ignoring percentages in Blur's settings log."""
    line = re.sub(r'\x1b\[[0-9;?]*[A-Za-z]', '', line).strip()
    # Blur logs e.g. "Motion blurred to 60fps (100%)" and
    # "Interpolated to 240fps with 1.00 timescale" before rendering starts.
    # Those describe settings and must not move the task progress bar.
    match = re.match(r'^(\d+(?:\.\d+)?)%\s+complete\s+\(\s*(\d+)\s*/\s*(\d+)', line, re.I)
    if match and int(match[3]):
        return min(99.0, int(match[2]) / int(match[3]) * 100)
    # VapourSynth's own compact progress line.
    match = re.match(r'^Frame:\s*(\d+)\s*/\s*(\d+)(?:\s|\(|$)', line, re.I)
    if match and int(match[2]):
        return min(99.0, int(match[1]) / int(match[2]) * 100)
    # Explicit percent-only status lines; ordinary log messages may contain
    # percentages for unrelated settings (output FPS, multipliers, etc.).
    match = re.match(r'^(?:(?:Render(?:ing)?|Progress)\s*:\s*)?(\d+(?:\.\d+)?)\s*%$', line, re.I)
    if match:
        return min(99.0, max(0.0, float(match[1])))
    # FFmpeg's key=value progress output.
    match = re.search(r'(?:^|\s)frame\s*=\s*(\d+)(?:\s|$)', line)
    if match and frames > 0:
        return min(99.0, int(match[1]) / frames * 100)
    return None


def task_environment(temp: Path, settings: Path, render_config: str) -> dict[str, str]:
    """Give only this Blur process private application settings and no update check."""
    appdata = temp/'appdata'
    target = appdata/'blur'
    target.mkdir(parents=True)
    app_config = settings/'blur.cfg'
    template = app_config.read_text(encoding='utf-8-sig') if app_config.is_file() else render_config.splitlines()[0]+'\n'
    content = make_config(template, {'check for updates':'false', 'render success notifications':'false',
                                   'render failure notifications':'false', 'notify about config overrides':'false'})
    (target/'blur.cfg').write_text(content,encoding='utf-8')
    (target/'.blur-config.cfg').write_text(render_config,encoding='utf-8')
    presets = settings/'presets.cfg'
    if presets.is_file(): shutil.copy2(presets,target/presets.name)
    env = os.environ.copy()
    env['APPDATA'] = str(appdata)
    return env


def run_cli(args: list[str], cwd: Path, env: dict[str,str], log_path: Path, frames: float,
            startup_retries: int) -> int:
    last = -1.0
    with log_path.open('wb') as log:
        for attempt in range(startup_retries+1):
            proc = subprocess.Popen(args, cwd=str(cwd), stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, creationflags=FLAGS, env=env)
            buffer = bytearray()
            try:
                while chunk := proc.stdout.read(1):
                    log.write(chunk)
                    if chunk in (b'\n', b'\r'):
                        line = buffer.decode('utf-8', errors='replace')
                        value = progress_value(line,frames)
                        if value is not None and value > last:
                            print(f'P {value:.3f}', flush=True)
                            last = value
                        buffer.clear()
                    elif len(buffer) < 16384:
                        buffer.extend(chunk)
                code = proc.wait()
            finally:
                if proc.poll() is None:
                    proc.kill()
                    proc.wait()
            # Installed Blur sometimes exits in its own startup before rendering.
            # Retry only this observed fail-fast code, before any positive progress.
            if (code & 0xffffffff) != 0xc0000409 or last > 0 or attempt >= startup_retries:
                return code
            message = f'Blur startup exited 0xC0000409; retry {attempt+1}/{startup_retries}'
            print(message,flush=True)
            log.write(('\n'+message+'\n').encode())
            time.sleep(1)
    return 1

def update_processing_mode(config: Path, mode: str, auto: bool | None = None) -> None:
    """Persist mode changes without rewriting user comments or other settings."""
    text=config.read_text(encoding='utf-8-sig')
    section=re.search(r'(?m)^\[blur\][ \t]*\r?$',text)
    if not section: raise ValueError('Configuration is missing [blur]')
    following=re.search(r'(?m)^\[[^]]+\][ \t]*\r?$',text[section.end():])
    end=section.end()+following.start() if following else len(text)
    body=text[section.end():end]
    newline='\r\n' if '\r\n' in text else '\n'
    changes={'processing_mode':mode}
    if auto is not None: changes['processing_mode_auto']='true' if auto else 'false'
    for key,value in changes.items():
        pattern=rf'(?m)^[ \t]*{key}[ \t]*=.*$'
        if re.search(pattern,body): body=re.sub(pattern,f'{key} = {value}',body,count=1)
        else: body=newline+f'{key} = {value}'+body
    mode_stage=config.parent/'blur_config.ini.blur-new'
    mode_stage.write_bytes((text[:section.end()]+body+text[end:]).encode('utf-8'))
    os.replace(mode_stage,config)


def contains_range(outer: dict, inner: dict) -> bool:
    return (outer['target_start']<=inner['target_start'] and
            inner['target_start']+inner['target_dur']<=outer['target_start']+outer['target_dur'])


def ranges_overlap(a: dict, b: dict, prefix: str) -> bool:
    return max(a[prefix+'_start'],b[prefix+'_start'])<min(a[prefix+'_start']+a[prefix+'_dur'],b[prefix+'_start']+b[prefix+'_dur'])


def select_mode(config: Path, source: Path, requested: str, wanted: dict, auto_mode: bool = False) -> tuple[str,bool]:
    """Apply per-clip mode rules; auto_mode marks a persisted promoted clip."""
    import hashlib
    requested=requested.strip().lower()
    if requested not in ('clip','full'): raise ValueError('processing_mode must be clip or full')
    state_path=config.parent/'blur_range_state.json'
    try: state=json.loads(state_path.read_text(encoding='utf-8'))
    except (FileNotFoundError,json.JSONDecodeError,ValueError): state={'version':1,'sources':{}}
    if not isinstance(state,dict) or not isinstance(state.get('sources'),dict): state={'version':1,'sources':{}}
    path_key=os.path.normcase(str(source.resolve()))
    key=hashlib.sha256(path_key.encode('utf-8')).hexdigest()[:24]
    records=state['sources'].get(key,[])
    if not isinstance(records,list): records=[]
    new=dict(wanted);new.update({'mode':requested,'updated':int(time.time())})
    effective=requested; auto=False
    # A clip is tracked by its source interval and timeline interval. Overlap with
    # a previously rendered range means it is the same clip being edited/moved.
    matches=[]
    for i,old in enumerate(records):
        if not isinstance(old,dict): continue
        same_source=old.get('target_start')==new['target_start'] and old.get('target_dur')==new['target_dur']
        if not (same_source or ranges_overlap(old,new,'target')): continue
        score=(100 if same_source else 0)+(5 if ranges_overlap(old,new,'target') else 0)
        matches.append((score,i,old,same_source))
    if matches:
        _,index,old,same_source=max(matches,key=lambda item:item[0])
        if requested=='full':
            effective='full'
        elif old.get('mode')=='full':
            # Choosing clip explicitly for a previously promoted/full clip resets
            # its baseline to the range requested now.
            effective='clip'
        elif same_source or contains_range(old,new):
            # Moving or trimming the render window to a subset keeps the clip path;
            # extending beyond the previously rendered window promotes to full.
            effective='clip'
        else:
            # Extend right or trim the head earlier: the old clip render lacks the
            # new frames. Promote this clip persistently to a complete render.
            effective='full'; auto=True
        records[index]=new
    else:
        # An automatic full render belongs to the promoted clip. Seeing an
        # unrelated clip afterwards restores the default clip-sized mode.
        if requested=='full' and auto_mode:
            effective='clip'
            update_processing_mode(config,'clip',False)
        records.append(new)
    new['mode']=effective
    state['sources'][key]=sorted(records,key=lambda item:item.get('updated',0),reverse=True)[:32]
    state_path.write_text(json.dumps(state,ensure_ascii=False,indent=2),encoding='utf-8')
    if auto:
        update_processing_mode(config,'full',True)
    print(f'MODE {effective}',flush=True)
    return effective,auto


def parse_range(args) -> dict | None:
    fields={'source_start':args.source_start_us,'source_dur':args.source_duration_us,'target_dur':args.target_duration_us}
    present=[value is not None for value in fields.values()]
    if not any(present): return None
    if not all(present): raise ValueError('Incomplete clip range arguments')
    if fields['source_start']<0 or fields['source_dur']<=0 or fields['target_dur']<=0:
        raise ValueError('Invalid clip range')
    # The legacy native layout has no separate target start argument; it is not
    # needed for cutting. Store zero so range bookkeeping has a uniform shape.
    return {**fields,'target_start':args.target_start_us or 0}


def timeline_filter(rate: Fraction, start_frame: int, source_frames: int, target_frames: int | None = None) -> str:
    """Select source frames without retiming and provide tail padding.

    Jianying applies the clip's own speed/timing after loading the cache. The
    internal numeric request window must never be used to stretch the video.
    Blur CLI drops its final output frame, so clip preprocessing asks for one
    padded frame to publish exactly source_frames at the original frame rate.
    """
    if target_frames is not None and target_frames!=source_frames:
        raise ValueError('Blur output must preserve source timing; timeline retiming is not supported here')
    return f'trim=start_frame={start_frame}:end_frame={start_frame+source_frames},setpts=PTS-STARTPTS,tpad=stop_mode=clone:stop=2'


def encode_frames(ffmpeg: Path, source: Path, destination: Path, vf: str, frames: int,
                  quality: int = 16) -> None:
    args=[str(ffmpeg),'-hide_banner','-loglevel','error','-nostdin','-y','-i',str(source),
          '-vf',vf,'-frames:v',str(frames),'-an','-c:v','libx264','-preset','fast','-crf',str(max(1,min(35,quality))),
          '-pix_fmt','yuv420p','-movflags','+faststart',str(destination)]
    result=subprocess.run(args,capture_output=True,creationflags=FLAGS)
    if result.returncode or not destination.is_file():
        error=result.stderr[-6000:].decode('utf-8',errors='replace')
        raise RuntimeError(f'FFmpeg range conversion failed (exit={result.returncode}): {error}')


def probe_audio(exe: Path, path: Path) -> dict | None:
    result=subprocess.run([str(exe),'-v','error','-select_streams','a:0','-show_entries',
        'stream=codec_type,sample_rate,channels,duration:format=duration','-of','json',str(path)],
        capture_output=True,text=True,check=True,creationflags=FLAGS)
    data=json.loads(result.stdout);streams=data.get('streams',[])
    if not streams: return None
    stream=streams[0]
    stream['duration']=float(stream.get('duration',data.get('format',{}).get('duration',0)) or 0)
    return stream


def finalize_clip(ffmpeg: Path, video: Path, audio_source: Path | None, destination: Path,
                  rate: Fraction, frames: int, render_start_us: int, render_duration_us: int,
                  quality: int, video_filter: str | None = None) -> None:
    """Encode a Jianying-compatible H.264 Main/AAC MP4 with reference timing.

    The native 6.0.0.11707 cache was measured as 60-fps H.264 Main in a 1/60
    track timescale plus stereo AAC at 44.1 kHz. Its audio is the original
    source audio over the same normal-speed render range as the video.
    """
    one=str(rate.numerator) if rate.denominator==1 else f'{rate.numerator}/{rate.denominator}'
    chain=f"[0:v]{video_filter or 'null'}[v]"
    args=[str(ffmpeg),'-hide_banner','-loglevel','error','-nostdin','-y','-i',str(video)]
    if audio_source is not None:
        start=f'{render_start_us/1_000_000:.6f}';duration=f'{render_duration_us/1_000_000:.6f}'
        args.extend(['-i',str(audio_source)])
        chain+=f';[1:a]atrim=start={start}:duration={duration},asetpts=PTS-STARTPTS,aresample=44100:first_pts=0[a]'
    args.extend(['-filter_complex',chain,'-map','[v]'])
    if audio_source is not None: args.extend(['-map','[a]'])
    args.extend(['-frames:v',str(frames)])
    if audio_source is None: args.append('-an')
    args.extend(['-c:v','libx264','-preset','fast','-profile:v','main','-level:v','5.1','-bf','0','-refs','1',
                 '-crf',str(max(1,min(35,quality))),'-pix_fmt','yuv420p','-r',one,'-fps_mode','cfr',
                 '-video_track_timescale',str(round(rate)),'-colorspace','bt709','-color_primaries','bt709',
                 '-color_trc','bt709','-color_range','tv'])
    if audio_source is not None: args.extend(['-c:a','aac','-b:a','192k','-ar','44100','-ac','2'])
    args.extend(['-movflags','+faststart',str(destination)])
    result=subprocess.run(args,capture_output=True,creationflags=FLAGS)
    if result.returncode or not destination.is_file():
        error=result.stderr[-8000:].decode('utf-8',errors='replace')
        raise RuntimeError(f'FFmpeg final clip encoding failed (exit={result.returncode}): {error}')


def validate_render(output: dict, rate: Fraction, width: int, height: int, expected_duration: float,
                    frames: int | None = None) -> None:
    stream=output['streams'][0]
    if (stream['width'],stream['height'])!=(width,height):
        raise ValueError('Blur changed video dimensions')
    if abs(float(fps_of(output)-rate))>0.002:
        raise ValueError('Blur changed frame rate')
    tolerance=max(1/float(rate)+0.001,2/float(rate))
    actual_frames=int(stream.get('nb_frames',0) or 0)
    if frames is not None and actual_frames and actual_frames!=frames:
        raise ValueError(f'Rendered frame count mismatch: {actual_frames} != {frames}')
    if abs(duration_of(output)-expected_duration)>tolerance:
        raise ValueError(f'Rendered video duration mismatch: {duration_of(output):.3f}s != {expected_duration:.3f}s')


def full_cache_path(config: Path, source: Path, cli: Path, render_config: str) -> Path:
    import hashlib
    stat=source.stat(); cli_stat=cli.stat()
    identity={'version':2,'source':os.path.normcase(str(source.resolve())),'size':stat.st_size,'mtime_ns':stat.st_mtime_ns,
              'blur_size':cli_stat.st_size,'blur_mtime_ns':cli_stat.st_mtime_ns,'config':render_config}
    key=hashlib.sha256(json.dumps(identity,ensure_ascii=False,sort_keys=True).encode('utf-8')).hexdigest()
    return config.resolve().parent/'blur_cache'/(key+'.mp4')


def collect_range(args, original: dict, rate: Fraction, settings: dict) -> dict | None:
    requested=parse_range(args)
    if requested is None: return None
    source_ms=original['streams'][0]
    available_us=round(duration_of(original)*1_000_000)
    # Native reference: the first window (--target-start/duration here) is the
    # actual original-source range to render at normal speed. The other pair is
    # Jianying's clip mapping metadata and must not retime or resize the result.
    start,duration=requested['target_start'],requested['target_dur']
    if start+duration>available_us+max(2000,1_000_000/float(rate)*2):
        raise ValueError(f'Render range exceeds source video: start {start} us, duration {duration} us, source {available_us} us')
    start_frame=round(Fraction(start,1_000_000)*rate)
    source_frames=max(1,round(Fraction(duration,1_000_000)*rate))
    requested.update({'start_frame':start_frame,'source_frames':source_frames,
                      'width':int(source_ms['width']),'height':int(source_ms['height']),'mode':settings['mode']})
    return requested


def run(config: Path, source: Path, destination: Path, *, mode: str = 'clip',
        source_start_us: int | None = None, source_duration_us: int | None = None,
        target_duration_us: int | None = None, target_start_us: int | None = None) -> None:
    cfg = configparser.ConfigParser(interpolation=None)
    with config.open(encoding='utf-8-sig') as f:
        cfg.read_file(f)
    for section in cfg.sections():
        for key, value in list(cfg[section].items()):
            if value.startswith('"') and value.endswith('"'):
                try: cfg[section][key] = json.loads(value)
                except json.JSONDecodeError: cfg[section][key] = value[1:-1]
    base = config.resolve().parent
    startup_retries = cfg.getint('bridge','startup_retries',fallback=10)
    if not 0 <= startup_retries <= 10:
        raise ValueError('startup_retries must be in [0, 10]')
    blur_dir = resolve(base, cfg.get('blur', 'directory'))
    cli = blur_dir / 'blur-cli.exe'
    ffmpeg = blur_dir / 'lib' / 'ffmpeg' / 'ffmpeg.exe'
    ffprobe = blur_dir / 'lib' / 'ffmpeg' / 'ffprobe.exe'
    source, destination = source.resolve(), destination.resolve()
    if source == destination:
        raise ValueError('Input and output must differ')
    for file in (cli, ffmpeg, ffprobe, source):
        if not file.is_file(): raise FileNotFoundError(file)
    original = probe(ffprobe, source)
    original_audio = probe_audio(ffprobe, source)
    rate = fps_of(original)
    requested_fps = cfg.get('blur', 'output_fps', fallback='source')
    if requested_fps != 'source' and Fraction(requested_fps) != rate:
        raise ValueError('Output FPS must match source FPS for Jianying clip alignment')
    config_path = cfg.get('blur', 'config_path', fallback='').strip()
    user_settings = Path(os.environ['APPDATA'])/'blur'
    template_path = resolve(base, config_path) if config_path else user_settings/'.blur-config.cfg'
    template = template_path.read_text(encoding='utf-8-sig')
    overrides = {'blur': 'true', 'blur amount': cfg.get('blur', 'amount', fallback='1'),
        'blur output fps': format(float(rate), '.12g'),
        'interpolated fps': cfg.get('blur', 'interpolated_fps', fallback='240'),
        'interpolation method': cfg.get('blur', 'interpolation_method', fallback='svp'),
        'quality': cfg.get('blur', 'quality', fallback='16'),
        'preview': 'false', 'detailed filenames': 'false', 'copy dates': 'false',
        'timescale': 'false', 'filters': 'false', 'debug': 'false', 'video container': 'mp4'}
    for ini_key, blur_key, default in (
        ('weighting', 'blur weighting', 'equal'), ('gamma', 'blur gamma', '1'),
        ('interpolate', 'interpolate', 'true'), ('deduplicate', 'deduplicate', 'true'),
        ('gpu_decoding', 'gpu decoding', 'true'), ('gpu_interpolation', 'gpu interpolation', 'true'),
        ('gpu_encoding', 'gpu encoding', 'false'), ('encode_preset', 'encode preset', 'h264'),
        ('svp_preset', 'svp interpolation preset', 'weak'),
        ('rife_model', 'rife model', 'rife-v4.26_ensembleFalse')):
        overrides[blur_key] = cfg.get('blur', ini_key, fallback=default)
    if not 0 < float(overrides['blur amount']) <= 10:
        raise ValueError('amount must be in (0, 10]')
    if float(overrides['interpolated fps']) < float(rate):
        raise ValueError('interpolated_fps must be at least source FPS')
    class Args: pass  # argparse-style range container shared with collect_range.
    parsed=Args();parsed.source_start_us=source_start_us;parsed.source_duration_us=source_duration_us
    parsed.target_duration_us=target_duration_us;parsed.target_start_us=target_start_us
    has_range=source_start_us is not None
    mode_state={'mode':mode}
    if has_range:
        # The native source range and target duration are required together.
        probe_range={'source_start':source_start_us,'source_dur':source_duration_us,'target_dur':target_duration_us,'target_start':target_start_us or 0}
        auto_mode=cfg.getboolean('blur','processing_mode_auto',fallback=False)
        mode_state['mode'],_=select_mode(config,source,mode,probe_range,auto_mode)
    mode=mode_state['mode']
    rng=collect_range(parsed,original,rate,mode_state)
    destination.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='jianying-blur-', dir=destination.parent) as temp:
        temp=Path(temp)
        blur_cfg=temp/'task.cfg'
        render_config=make_config(template,overrides)
        blur_cfg.write_text(render_config,encoding='utf-8')
        env=task_environment(temp,user_settings,render_config)
        rendered=temp/'render.mp4'
        render_input=source
        progress_frames=duration_of(original)*float(rate)
        expected_duration=duration_of(original)
        expected_frames=None
        quality=int(cfg.get('blur','quality',fallback=16))
        if rng and mode=='clip':
            render_input=temp/'clip-input.mp4'
            vf=timeline_filter(rate,rng['start_frame'],rng['source_frames'])
            encode_frames(ffmpeg,source,render_input,vf,rng['source_frames']+1,quality=10)
            prepared=probe(ffprobe,render_input)
            if int(prepared['streams'][0].get('nb_frames',0))!=rng['source_frames']+1:
                raise RuntimeError('Clip preprocessing produced an unexpected frame count')
            progress_frames=rng['source_frames']+1
            expected_duration=rng['target_dur']/1_000_000
            expected_frames=rng['source_frames']
            print(f'Clip preprocessing: {rng["source_frames"]} source frames, original timing preserved',flush=True)
        cache=None
        if rng and mode=='full':
            cache=full_cache_path(config,source,cli,render_config)
        reuse=False
        if cache and cache.is_file():
            try:
                reusable=probe(ffprobe,cache)
                validate_render(reusable,rate,rng['width'],rng['height'],duration_of(original),None)
                reuse=True
            except Exception:
                reuse=False
        if reuse:
            print('Reusing validated full Blur cache',flush=True)
            rendered=cache
        else:
            print('Starting Blur CLI',flush=True)
            print('P 0',flush=True)
            args=[str(cli),'-i',str(render_input),'-o',str(rendered),'-c',str(blur_cfg),'-v']
            code=run_cli(args,blur_dir,env,temp/'cli.log',progress_frames,startup_retries)
            if code or not rendered.is_file():
                tail=(temp/'cli.log').read_bytes()[-10000:].decode('utf-8',errors='replace')
                raise RuntimeError(f'Blur failed (exit={code}): {tail}')
            output=probe(ffprobe,rendered)
            validate_render(output,rate,rng['width'] if rng else original['streams'][0]['width'],
                            rng['height'] if rng else original['streams'][0]['height'],
                            expected_duration,expected_frames)
        if cache and not reuse:
            cache.parent.mkdir(parents=True,exist_ok=True)
            cache_stage=cache.with_suffix('.blur-new')
            shutil.copyfile(rendered,cache_stage)
            stage_probe=probe(ffprobe,cache_stage)
            validate_render(stage_probe,rate,rng['width'],rng['height'],duration_of(original),None)
            os.replace(cache_stage,cache)
            print('Saved validated full Blur cache',flush=True)
        publish=rendered
        if rng:
            # Publish the native contract: original-speed render range, H.264
            # Main in a frame timescale, and matching original audio in AAC.
            publish=temp/'clip-output.mp4'
            vf=None if mode=='clip' else timeline_filter(rate,rng['start_frame'],rng['source_frames'])
            finalize_clip(ffmpeg,rendered,source if original_audio is not None else None,publish,rate,
                          rng['source_frames'],rng['target_start'],rng['target_dur'],quality,vf)
            checked=probe(ffprobe,publish)
            validate_render(checked,rate,rng['width'],rng['height'],rng['target_dur']/1_000_000,rng['source_frames'])
            if original_audio is not None:
                audio=probe_audio(ffprobe,publish)
                if not audio or int(audio['sample_rate'])!=44100 or int(audio['channels'])!=2:
                    raise ValueError('Final Blur clip must contain stereo AAC audio at 44.1 kHz')
                if abs(audio['duration']-rng['target_dur']/1_000_000)>max(0.12,2/float(rate)):
                    raise ValueError('Final Blur clip audio duration does not match video')
            print(f'Published clip: {rng["source_frames"]} frames, {rng["target_dur"]/1_000_000:.3f}s, audio={original_audio is not None}',flush=True)
        else:
            output=probe(ffprobe,rendered)
            validate_render(output,rate,original['streams'][0]['width'],original['streams'][0]['height'],duration_of(original),None)
        os.replace(publish,destination)
        print('P 100',flush=True)
        print('Blur completed and output validated',flush=True)

if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--config', type=Path, required=True)
    parser.add_argument('--input', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--mode', default='clip')
    parser.add_argument('--source-start-us', type=int)
    parser.add_argument('--source-duration-us', type=int)
    parser.add_argument('--target-start-us', type=int)
    parser.add_argument('--target-duration-us', type=int)
    args = parser.parse_args()
    try:
        run(args.config, args.input, args.output, mode=args.mode, source_start_us=args.source_start_us,
            source_duration_us=args.source_duration_us, target_duration_us=args.target_duration_us,
            target_start_us=args.target_start_us)
    except Exception as exc:
        print(f'ERROR {exc}', flush=True)
        sys.exit(1)

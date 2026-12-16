"""Media conversion only; executables configurable via MEVA_FFMPEG_PATH/MEVA_FFPROBE_PATH."""
import json,os,shutil,subprocess
from pathlib import Path
import av
import numpy as np

def executable(name):
    value=os.environ.get('MEVA_'+name.upper()+'_PATH',name)
    found=shutil.which(value)
    if not found:raise ValueError(f'{name} が見つかりません。実行パスを設定してください')
    return found

def probe(path):
    return json.loads(subprocess.check_output([executable('ffprobe'),'-v','error','-show_streams','-show_format','-of','json',str(path)],timeout=120))

def scene_to_grid(source,target,indices,fps,expected_count,progress=lambda s:None):
    if Path(target).exists():raise FileExistsError(target)
    indices=np.asarray(indices,dtype=int)
    if np.any(np.diff(indices)<0):raise ValueError('Frame mapping must be monotonic')
    info=probe(source);stream=next(s for s in info['streams'] if s['codec_type']=='video')
    width,height=stream['width'],stream['height'];out=0;decoded=0;pts=[]
    log=Path(target).with_suffix('.ffmpeg.log')
    with log.open('wb') as errors:
        proc=subprocess.Popen([executable('ffmpeg'),'-hide_banner','-loglevel','error','-n','-f','rawvideo','-pix_fmt','rgb24','-s',f'{width}x{height}','-r',str(fps),'-i','pipe:0','-an','-c:v','libx264','-preset','veryfast','-crf','20','-pix_fmt','yuv420p','-g',str(max(1,round(float(fps)))),'-movflags','+faststart',str(target)],stdin=subprocess.PIPE,stderr=errors)
        try:
            with av.open(str(source)) as container:
                for i,frame in enumerate(container.decode(video=0)):
                    decoded+=1;pts.append(float(frame.time) if frame.time is not None else None)
                    if out<len(indices) and indices[out]==i:
                        data=frame.to_ndarray(format='rgb24').tobytes()
                        while out<len(indices) and indices[out]==i:proc.stdin.write(data);out+=1
                    if i%90==0:progress(f'動画変換 {out}/{len(indices)}')
            proc.stdin.close()
            if proc.wait(timeout=180)!=0:raise ValueError('FFmpeg failed: '+log.read_text(errors='replace')[-2000:])
            if decoded!=expected_count:raise ValueError(f'.time件数 {expected_count} と動画フレーム {decoded} が不一致')
            if out!=len(indices):raise ValueError('Not all mapped frames were decoded')
        except BaseException:
            if proc.poll() is None:proc.kill();proc.wait()
            raise
    output=probe(target);output_stream=next(s for s in output['streams'] if s['codec_type']=='video')
    if int(output_stream.get('nb_frames',0))!=len(indices):raise ValueError('Output frame count mismatch')
    return dict(width=width,height=height,decoded_frames=decoded,encoded_frames=out,source_pts=pts)

def external_to_mp4(source,target):
    # Preserve source timing/audio; no UTC offset and no common-rate conversion.
    if Path(target).exists():raise FileExistsError(target)
    result=subprocess.run([executable('ffmpeg'),'-hide_banner','-loglevel','error','-n','-i',str(source),'-map','0:v:0','-map','0:a?','-vf','bwdif=mode=send_frame:parity=auto:deint=interlaced','-c:v','libx264','-preset','veryfast','-crf','20','-pix_fmt','yuv420p','-c:a','aac','-movflags','+faststart',str(target)],capture_output=True,timeout=3600)
    if result.returncode:raise ValueError(result.stderr.decode(errors='replace')[-2000:])
    return probe(target)

"""Read-only source inventory. Does not run sync, conversion or frame decoding."""
import csv
import math
import struct
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path

from server.capsule_data import external_view_numbers, inventory, owner, read
from server.multimodal.storage import within

VIDEO_SUFFIXES = {'.mp4', '.mts', '.m2ts', '.mov'}


def utc_stamp(value):
    seconds, ns = divmod(int(value), 1_000_000_000)
    return datetime.fromtimestamp(seconds, timezone.utc).strftime('%Y-%m-%d %H:%M:%S') + f'.{ns // 1_000_000:03d} UTC'


def numeric(value):
    try:
        number = float(value)
        return number if math.isfinite(number) else None
    except (ValueError, TypeError):
        return None


@lru_cache(maxsize=96)
def csv_info(filename, size, modified, rate, motion):
    count = 0
    first = last = None
    start = None
    found = False
    ns = False
    with Path(filename).open(encoding='utf-8-sig', newline='') as file:
        rows = csv.reader(file)
        for row in rows:
            fields = [value.strip() for value in row]
            if not found:
                if fields and fields[0] == 'Time Info':
                    time = next(rows, [])
                    if len(time) >= 3:
                        try:
                            start = datetime.strptime(time[1] + ' ' + time[2], '%d.%m.%Y %H:%M:%S').isoformat(' ')
                        except ValueError:
                            pass
                    continue
                found = any('_q_gs_w' in value for value in fields) if motion else bool(fields and 'timestamp' in fields[0].lower())
                if found:
                    ns = bool(fields and '[ns]' in fields[0])
                continue
            if not fields or not any(fields):
                continue
            count += 1
            if ns:
                try:
                    stamp = int(fields[0])
                    if first is None:
                        first = stamp
                    last = stamp
                except ValueError:
                    pass
    if not found:
        raise ValueError('CSV header is unavailable')
    return dict(frame_count=count, duration_seconds=(last-first)/1e9 if first is not None else count/rate,
                start_time=utc_stamp(first) if first is not None else start)


@lru_cache(maxsize=96)
def video_info(filename, size, modified, time_size, time_modified):
    import av
    result = dict(frame_count=None, duration_seconds=None, start_time=None, sampling_rate_hz=None)
    with av.open(filename) as container:
        stream = next(iter(container.streams.video), None)
        if stream is None:
            raise ValueError('Video stream is unavailable')
        result['sampling_rate_hz'] = numeric(stream.average_rate)
        result['frame_count'] = int(stream.frames) or None
        duration = float(stream.duration * stream.time_base) if stream.duration is not None else (container.duration / av.time_base if container.duration is not None else None)
        result['duration_seconds'] = numeric(duration)
        result['start_time'] = stream.metadata.get('creation_time') or container.metadata.get('creation_time')
    times = Path(filename).with_suffix('.time')
    if time_size >= 16 and time_size % 8 == 0:
        with times.open('rb') as file:
            first = struct.unpack('<q', file.read(8))[0]
            file.seek(-8, 2)
            last = struct.unpack('<q', file.read(8))[0]
        result.update(frame_count=time_size//8, start_time=utc_stamp(first), duration_seconds=(last-first)/1e9)
    return result


def source_streams(cap):
    data = inventory(cap)
    sourcecap = owner(cap)
    metadata = read(Path(cap)/'metadata.json')
    recordings = []
    external_rows = []
    for source in data['sources']:
        if source['id'] == 'legacy_meva':
            files = [within(sourcecap, metadata['meva_source']['file'])]
        else:
            directory = within(sourcecap/'sources', source['id'])
            files = sorted(within(directory, file.relative_to(directory)) for file in directory.rglob('*') if file.is_file())
        streams = []
        for file in files:
            kind = source['type']
            sensor = file.name.lower()
            video = file.suffix.lower() in VIDEO_SUFFIXES
            if kind == 'MEVA' and file.suffix.lower() == '.csv':
                label, rate = 'Motion', 100
            elif kind == 'NEON' and sensor in {'imu.csv', 'gaze.csv'}:
                label, rate = ('Head IMU', 125) if sensor == 'imu.csv' else ('Gaze', 200)
            elif kind == 'NEON' and video:
                label, rate = ('Egocentric Vision', 30) if 'scene' in sensor else ('Eye Camera', None)
            elif kind == 'VIDEO' and video:
                label, rate = 'Exocentric Vision', None
            else:
                continue
            row = dict(id=source['id']+'/'+file.name, name=file.stem, data_type=label,
                       sampling_rate_hz=rate, frame_count=None, duration_seconds=None, start_time=None, status='unavailable')
            if label == 'Exocentric Vision':
                row['media_type'] = 'external_camera'
                external_rows.append((file.relative_to(sourcecap).as_posix(), row))
            elif label in {'Egocentric Vision', 'Gaze'}:
                row['media_type'] = 'egovision' if label == 'Egocentric Vision' else 'gaze'
            try:
                stat = file.stat()
                if video:
                    times = file.with_suffix('.time')
                    ts = times.stat() if times.is_file() else None
                    info = video_info(str(file), stat.st_size, stat.st_mtime_ns, ts.st_size if ts else 0, ts.st_mtime_ns if ts else 0)
                    row.update(info)
                    if rate is not None:
                        row['sampling_rate_hz'] = rate
                else:
                    row.update(csv_info(str(file), stat.st_size, stat.st_mtime_ns, rate, kind == 'MEVA'))
                row['status'] = 'ready'
            except (OSError, ValueError, OverflowError, ImportError, csv.Error) as error:
                row['error'] = str(error)
            streams.append(row)
        order = {'Motion':0, 'Egocentric Vision':1, 'Gaze':2, 'Head IMU':3, 'Eye Camera':4, 'Exocentric Vision':5}
        streams.sort(key=lambda stream: order.get(stream['data_type'], 9))
        recordings.append(dict(id=source['id'], type=source['type'], name=' / '.join(row['name'] for row in streams) if source['type']=='VIDEO' else source['name'], note=source['note'], streams=streams))
    numbers = external_view_numbers(cap, (path for path, _ in external_rows))
    for path, row in external_rows:
        row['media_number'] = numbers[path]
    return dict(recordings=recordings, stream_count=sum(len(row['streams']) for row in recordings))

"""Media I/O. Only local files, fixed executables, no shell. Jobs are cancellable."""

import contextlib
import math
import os
import shutil
import subprocess as sp
import sys
import tempfile
import threading
import time
from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path

import av
import numpy as np
from effects import SR, Motion, Stereo, Tape, envelope, mix
from model import RATES, Output

BASE = Path(getattr(sys, "_MEIPASS", Path(__file__).parent))
FF = BASE / "ffmpeg.exe" if getattr(sys, "frozen", False) else BASE.parent / ".dev" / "ffmpeg.exe"
if not FF.is_file() and not getattr(sys, "frozen", False):
    FF = Path(shutil.which("ffmpeg") or "ffmpeg.exe")


@dataclass(frozen=True)
class Media:
    path: Path
    width: int
    height: int
    fps: Fraction
    duration: float
    audio: bool
    hdr: str = ""
    codec: str = ""
    rotation: int = 0


def probe(path):
    path = Path(path).resolve()
    if not path.is_file():
        raise ValueError("Не найден исходный файл " + str(path))
    with av.open(str(path), options={"protocol_whitelist": "file,pipe"}) as container:
        v = next(
            (x for x in container.streams.video if not x.disposition & av.stream.Disposition.attached_pic),
            None,
        )
        if v is None:
            raise ValueError("Файл без видеодорожки")
        duration = (
            float(v.duration * v.time_base) if v.duration else (container.duration or 0) / av.time_base
        )
        if not math.isfinite(duration) or duration <= 0:
            raise ValueError("Не удалось определить длительность видео")
        approx = float(v.average_rate or v.guessed_rate or v.base_rate or 30)
        fps = Fraction(approx).limit_denominator(1001)
        for rate in (
            24,
            25,
            30,
            50,
            60,
            120,
            Fraction(24000, 1001),
            Fraction(30000, 1001),
            Fraction(60000, 1001),
        ):
            if abs(approx - float(rate)) < float(rate) * 0.00046:
                fps = Fraction(rate)
                break
        if not 1 <= fps <= 240:
            fps = Fraction(30)
        frame = next(container.decode(v), None)
        if frame is None:
            raise ValueError("Нет декодируемых кадров")
        w, h = round(frame.width * float(v.sample_aspect_ratio or 1)), frame.height
        rotation = int(frame.rotation)
        if abs(rotation) % 180 == 90:
            w, h = h, w
        hdr = {18: "HLG", 16: "PQ"}.get(int(frame.color_trc), "")
        return Media(
            path, w, h, fps, duration, bool(container.streams.audio), hdr, v.codec_context.name, rotation
        )


def geometry(media, settings, preview=False):
    w, h = media.width, media.height
    if settings.aspect == 1:
        w, h = min(w, h * 4 / 3), min(h, w * 3 / 4)
    elif settings.aspect == 2:
        w, h = max(w, h * 4 / 3), max(h, w * 3 / 4)
    limit = 960 if preview else (0, 1920, 1280, 960)[settings.size]
    factor = min(1.0, limit / max(w, h)) if limit else 1.0
    return max(2, round(w * factor / 2) * 2), max(2, round(h * factor / 2) * 2)


def rate_for(media, settings):
    return Fraction(RATES[settings.fps]) if settings.fps else media.fps


def video_filter(media, w, h, aspect, fps):
    parts = [f"fps={fps}:start_time=0"]
    scale = f"scale={w}:{h}:reset_sar=1:flags=bicubic"
    if aspect:
        scale += ":force_divisible_by=2:force_original_aspect_ratio=" + (
            "increase" if aspect == 1 else "decrease"
        )
    if not media.hdr:
        scale += ":out_color_matrix=bt709:out_range=tv"
    parts.append(scale)
    if aspect:
        parts.append(f"crop={w}:{h}" if aspect == 1 else f"pad={w}:{h}:(ow-iw)/2:(oh-ih)/2")
    if media.hdr:
        parts += [
            "zscale=t=linear:npl=100",
            "format=gbrpf32le",
            "zscale=p=bt709",
            "tonemap=mobius:param=0.3:desat=1.5:peak=10",
            "zscale=t=bt709:m=bt709:r=tv",
        ]
    return ",".join(parts + ["format=yuv420p", "setsar=1"])


class Cancelled(Exception):
    pass


class Job:
    def __init__(self, report=lambda p, msg: None):
        self.report = report
        self.stop = threading.Event()
        self.lock = threading.Lock()
        self.procs = set()

    def cancel(self):
        self.stop.set()
        with self.lock:
            for proc in self.procs:
                with contextlib.suppress(OSError):
                    proc.kill()

    def check(self):
        if self.stop.is_set():
            raise Cancelled()

    @contextlib.contextmanager
    def pipe(self, args, writing=False):
        self.check()
        cmd = [str(FF), "-nostdin", "-v", "error", "-y", *map(str, args)]
        with tempfile.TemporaryFile() as err:
            with self.lock:
                self.check()
                proc = sp.Popen(
                    cmd,
                    stdin=sp.PIPE if writing else sp.DEVNULL,
                    stdout=sp.DEVNULL if writing else sp.PIPE,
                    stderr=err,
                    creationflags=getattr(sp, "CREATE_NO_WINDOW", 0),
                )
                self.procs.add(proc)
            stream = proc.stdin if writing else proc.stdout
            try:
                try:
                    yield stream
                    stream.close()
                except BrokenPipeError:
                    # Encoder failure can propagate into the decoder's context.
                    # Stop it before waiting on a pipe nobody is reading.
                    if not writing:
                        with contextlib.suppress(OSError):
                            proc.kill()
                        raise
                    proc.wait()
                    self.check()
                    if not proc.returncode:
                        raise
                except BaseException:
                    with contextlib.suppress(OSError):
                        proc.kill()
                    raise
                proc.wait()
                self.check()
                if proc.returncode:
                    err.seek(0)
                    raise RuntimeError(
                        err.read(1800).decode("utf8", "replace").strip() or "FFmpeg прервал обработку"
                    )
            finally:
                with contextlib.suppress(OSError):
                    stream.close()
                if proc.poll() is None:
                    with contextlib.suppress(OSError):
                        proc.kill()
                proc.wait()
                with self.lock:
                    self.procs.discard(proc)

    def call(self, args):
        with self.pipe(args) as stream:
            return stream.read()


def source(media, begin=0):
    return (
        ["-protocol_whitelist", "file,pipe"]
        + (["-ss", f"{begin:.9f}"] if begin else [])
        + ["-i", media.path]
    )


def windows(spans, rate, begin, frames, video):
    result = []
    for c in sorted(spans, key=lambda a: a.start):
        if not c.enabled or not (c.amount if video else c.sound):
            continue
        # First sample/frame whose presentation time is within [start,end).
        start = math.ceil((c.start - begin) * rate - 1e-6)
        end = math.ceil((c.end - begin) * rate - 1e-6)
        if end > 0 and start < frames and end > start:
            result.append((max(0, start), min(frames, end), c))
    return result


def soundtrack(job, media, settings, spans, begin, seconds, path):
    total = round(seconds * SR)
    args = source(media, begin) + [
        "-map",
        "0:a:0",
        "-vn",
        "-af",
        f"aresample={SR}:async=1:first_pts=0,apad,atrim=end_sample={total}",
        "-ar",
        SR,
        "-ac",
        "2",
        "-f",
        "f32le",
        "-",
    ]
    out = ["-f", "f32le", "-ar", SR, "-ac", "2", "-i", "-", "-c:a", "aac", "-b:a", "224k", path]
    steps = windows(spans, SR, begin, total, False)
    gain = 10 ** (settings.volume / 20)
    n = 0
    dsp = None
    with job.pipe(out, True) as write, job.pipe(args) as read:
        while chunk := read.read(8 * SR):
            job.check()
            samples = np.frombuffer(chunk, "<f4").reshape(-1, 2).copy()
            end = n + len(samples)
            while steps and steps[0][0] < end:
                a, b, c = steps[0]
                if dsp is None:
                    dsp = Stereo(c)
                i, j = max(0, a - n), min(len(samples), b - n)
                samples[i:j] = dsp.process(samples[i:j], n + i - a, b - a)
                if end < b:
                    break
                steps.pop(0)
                dsp = None
            samples *= gain
            # Soft knee only near full scale, no makeup gain outside effects.
            high = np.abs(samples) > 0.925
            if np.any(high):
                peak = samples[high]
                samples[high] = np.sign(peak) * (0.925 + 0.065 * np.tanh((np.abs(peak) - 0.925) / 0.065))
            write.write(np.nan_to_num(samples, copy=False).tobytes())
            n = end
            job.report(min(8, round(n * 8 / total)), "Обработка звука")
    if not n:
        raise ValueError("Не удалось прочитать аудиодорожку")


def render(job, media, settings, spans, target, preview=False, begin=0, end=None):
    target = Path(target).resolve()
    if target == media.path or (target.exists() and target.samefile(media.path)):
        raise ValueError("Выбери другое имя, чтобы сохранить оригинал")
    # Motion estimation must see the same blocks as final export. Only shrink after DSP.
    w, h = geometry(media, settings)
    fps = rate_for(media, settings)
    stop = media.duration if end is None else min(end, media.duration)
    begin = round(begin * float(fps)) / float(fps)
    total = max(1, round((stop - begin) * float(fps)))
    seconds = total / float(fps)
    steps = windows(spans, float(fps), begin, total, True)
    with tempfile.TemporaryDirectory(prefix=".nvgh-", dir=target.parent, ignore_cleanup_errors=True) as tmp:
        tmp = Path(tmp)
        soundtrack_path = tmp / "audio.m4a"
        args = ["-f", "rawvideo", "-pix_fmt", "yuv420p", "-s", f"{w}x{h}", "-r", fps, "-i", "-"]
        if media.audio:
            soundtrack(job, media, settings, spans, begin, seconds, soundtrack_path)
            args += ["-i", soundtrack_path, "-map", "0:v:0", "-map", "1:a:0", "-c:a", "copy"]
        job.report(8, "Подготовка видео")
        vf = video_filter(media, w, h, settings.aspect, fps)
        readargs = source(media, begin) + [
            "-map",
            "0:V:0",
            "-an",
            "-vf",
            vf + ",tpad=stop_mode=clone:stop=3",
            "-frames:v",
            total,
            "-f",
            "rawvideo",
            "-",
        ]
        output = tmp / "result.mp4"
        if preview and max(w, h) > 1120:
            tw, th = geometry(media, settings, True)
            args += ["-vf", f"scale={tw}:{th}:flags=bicubic,setsar=1"]
        q = (18, 15, 23)[settings.quality]
        if settings.encoder and not preview:
            args += [
                "-c:v",
                "h264_amf",
                "-quality",
                "quality",
                "-rc",
                "cqp",
                "-qp_i",
                q + 1,
                "-qp_p",
                q + 4,
            ]
        else:
            args += [
                "-c:v",
                "libx264",
                "-preset",
                "ultrafast" if preview else ("veryfast", "fast", "ultrafast")[settings.quality],
                "-crf",
                19 if preview else q,
            ]
        args += [
            "-pix_fmt",
            "yuv420p",
            "-colorspace",
            "bt709",
            "-color_primaries",
            "bt709",
            "-color_trc",
            "bt709",
            "-bsf:v",
            "h264_metadata=colour_primaries=1:transfer_characteristics=1:matrix_coefficients=1",
            "-movflags",
            "+faststart",
            output,
        ]
        started = time.monotonic()
        last_report = 0
        n = 0
        size = w * h * 3 // 2
        previous = effect = None
        with job.pipe(args, True) as write, job.pipe(readargs) as read:
            while data := read.read(size):
                job.check()
                if len(data) != size:
                    raise RuntimeError("Неполный видеокадр")
                img = np.frombuffer(data, dtype="uint8").reshape(h * 3 // 2, w)
                if steps and steps[0][0] <= n:
                    a, b, c = steps[0]
                    if effect is None:
                        effect = (Motion if c.style < 4 else Tape)(w, h, fps, c)
                    ref = previous
                    if n == a and c.style < 4 and c.donor >= 0:
                        t = max(0, min(c.donor, media.duration - 1 / float(media.fps)))
                        grab = job.call(
                            source(media, t)
                            + [
                                "-map",
                                "0:V:0",
                                "-an",
                                "-vf",
                                vf.replace(f"fps={fps}:start_time=0,", ""),
                                "-frames:v",
                                "1",
                                "-f",
                                "rawvideo",
                                "-",
                            ]
                        )
                        if len(grab) != size:
                            raise ValueError("Выбери опорный кадр ближе к началу ролика")
                        ref = np.frombuffer(grab, dtype="uint8").reshape(h * 3 // 2, w)
                    wet = effect.process(img, ref, n - a)
                    amount = (
                        c.amount * 0.01 * float(envelope(n - a + 0.5, b - a, c.fade * float(fps) / 1000))
                    )
                    data = mix(img, wet, amount).tobytes()
                    if n + 1 >= b:
                        steps.pop(0)
                        effect = None
                write.write(data)
                previous = img
                n += 1
                now = time.monotonic()
                if now - last_report > 0.16:
                    last_report = now
                    remain = (now - started) * (total - n) / n
                    eta = f"  ·  ~{round(remain)} с" if n > 15 and remain > 2 else ""
                    job.report(8 + round(90 * n / total), f"Кадр {n} / {total}" + eta)
        job.check()
        if n != total:
            raise ValueError(f"Длина видео не совпала с метаданными ({n} из {total} кадров)")
        job.report(99, "Запись MP4")
        with av.open(str(output)) as chk:
            if chk.streams.video[0].frames != total or bool(chk.streams.audio) != media.audio:
                raise RuntimeError("Не удалось проверить результат кодирования")
        job.check()
        os.replace(output, target)
    return target, begin, seconds


def needs_proxy(media):
    return (
        media.hdr
        or media.codec not in ("h264", "vp9", "mpeg4", "hevc", "av1")
        or max(media.width, media.height) > 2560
    )


def browse_media(job, media, folder, notify):
    """Report a timeline strip, waveform and optional SDR viewing copy asynchronously."""
    job.check()
    if needs_proxy(media):
        w, h = geometry(media, Output(), True)
        vf = video_filter(media, w, h, 0, min(media.fps, Fraction(60)))
        frame = job.call(
            source(media)
            + [
                "-map",
                "0:V:0",
                "-an",
                "-vf",
                vf,
                "-frames:v",
                1,
                "-f",
                "rawvideo",
                "-pix_fmt",
                "rgb24",
                "-",
            ]
        )
        if len(frame) == w * h * 3:
            notify("poster", np.frombuffer(frame, dtype="uint8").reshape(h, w, 3))
    if media.audio:
        # Mono analysis only, resampled from the original stereo track.
        analysis_rate = max(100, min(8000, int(16000000 / media.duration)))
        data = job.call(
            source(media) + ["-map", "0:a:0", "-vn", "-ar", analysis_rate, "-ac", 1, "-f", "s16le", "-"]
        )
        samples = np.frombuffer(data, "<i2")
        if len(samples) and media.duration >= 1 / analysis_rate:
            # Keep waveform aligned when the audio track ends before the video.
            total_samples = round(analysis_rate * media.duration)
            stride = max(1, total_samples // 4000)
            peaks = np.zeros((total_samples + stride - 1) // stride, dtype="float32")
            kept = min(len(samples) // stride, len(peaks))
            if kept:
                peaks[:kept] = np.max(
                    np.abs(samples[: kept * stride].reshape(-1, stride).astype("float32")), axis=1
                )
            peaks = (peaks / max(float(np.max(peaks)), 1)) ** 0.58
            notify("wave", peaks)
    job.check()
    src = media.path
    # Prepare a seekable SDR copy for phone HDR and codecs that the Qt player may not have.
    if needs_proxy(media):
        proxy = folder / "view.mp4"
        w, h = geometry(media, Output(), True)
        rate = min(media.fps, Fraction(60))
        vf = video_filter(media, w, h, 0, rate)
        args = source(media) + [
            "-map",
            "0:V:0",
            "-map",
            "0:a:0?",
            "-vf",
            vf,
            "-c:v",
            "libx264",
            "-g",
            15,
            "-preset",
            "ultrafast",
            "-crf",
            18,
            "-c:a",
            "aac",
            "-b:a",
            "160k",
            "-ac",
            2,
            "-progress",
            "pipe:1",
            "-nostats",
            proxy,
        ]
        with job.pipe(args) as pipe:
            for line in pipe:
                if line.startswith(b"out_time_us=") and line[12:].strip().isdigit():
                    job.report(min(99, round(int(line[12:]) * 1e-4 / media.duration)), "Подготовка SDR")
        notify("proxy", proxy)
        src = proxy
    count = max(12, min(96, round(media.duration * 1.1)))
    # Random seeking avoids decoding an entire long file just for thumbnails.
    with av.open(str(src), options={"protocol_whitelist": "file,pipe"}) as con:
        stream = con.streams.video[0]
        stream.thread_type = "SLICE"
        stream.thread_count = 3
        for i in range(count):
            job.check()
            t = (i + 0.33) / count * media.duration
            con.seek(int(t / float(stream.time_base)) + (stream.start_time or 0), stream=stream)
            for frame in con.decode(stream):
                job.check()
                if frame.time is not None and frame.time < t - 0.055:
                    continue
                arr = frame.reformat(width=120, height=68, format="rgb24").to_ndarray()
                if frame.rotation:
                    arr = np.rot90(arr, round(frame.rotation / 90))
                notify("thumb", (i, count, np.ascontiguousarray(arr)))
                break
    return True

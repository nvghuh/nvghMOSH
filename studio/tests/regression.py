"""Regression cases for native processing, timing, metadata and cancellation."""

import sys
import tempfile
from pathlib import Path

import av
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from effects import SR, Stereo
from engine import Cancelled, Job, probe, render, windows
from model import Clip, Output, load_project, save_project


def pcm(file):
    return np.frombuffer(Job().call(["-i", file, "-vn", "-ar", 48000, "-ac", 1, "-f", "f32le", "-"]), "<f4")


def test():
    with tempfile.TemporaryDirectory() as tmp:
        d = Path(tmp)
        f = d / "Проект.mov"
        target = d / "Проект — готово.mp4"
        Job().call(
            [
                "-f",
                "lavfi",
                "-i",
                "testsrc2=s=480x270:r=30000/1001:d=4",
                "-f",
                "lavfi",
                "-i",
                "sine=f=337:sample_rate=48000:duration=4",
                "-c:v",
                "libx264",
                "-c:a",
                "aac",
                f,
            ]
        )
        m = probe(f)
        clips = [
            Clip(0.5, 1.43, donor=2.7),
            Clip(1.43, 1.97).change(1),
            Clip(2, 2.4).change(2),
            Clip(2.4, 2.71).change(3),
            Clip(2.71, 3.04).change(4),
            Clip(3.12, 3.6).change(5),
        ]
        assert windows(clips, 30, 0, 120, True)[0][:2] == (15, 43)
        save_project(d / "test.nmosh", f, clips, Output())
        assert load_project(d / "test.nmosh") == (f, clips, Output())
        print("project OK", flush=True)
        render(Job(), m, Output(), clips, target)
        with av.open(target) as con:
            frame = next(con.decode(video=0))
            assert frame.color_trc == 1 and frame.color_primaries == 1 and frame.colorspace == 1
            assert con.streams.video[0].frames == 120
            assert (
                abs(float(con.streams.audio[0].duration * con.streams.audio[0].time_base) - 4.004) < 0.002
            )
        a, b = pcm(f), pcm(target)
        assert np.corrcoef(a[500:20000], b[500:20000])[0, 1] > 0.99
        assert np.corrcoef(a[-14000:-4000], b[len(a) - 14000 : len(a) - 4000])[0, 1] > 0.99
        assert np.mean(np.abs(a[30000:60000] - b[30000:60000])) > 0.01
        print("fractional fps, clean audio boundaries, stereo FX, color OK", flush=True)
        rotated = d / "portrait.mp4"
        Job().call(["-display_rotation:v:0", "90", "-i", f, "-c:v", "copy", "-an", rotated])
        vertical = probe(rotated)
        assert vertical.width == 270 and vertical.height == 480 and not vertical.audio
        for aspect in [0, 1, 2]:
            render(Job(), vertical, Output(aspect=aspect, fps=3), clips, target)
            result = probe(target)
            assert result.fps == 25 and not result.audio
            assert (
                result.height == 480 if aspect == 0 else abs(result.width / result.height - 4 / 3) < 0.015
            )
        print("rotation, 4:3 crop and fit, silent video OK", flush=True)
        size = target.stat().st_size
        job = Job()
        job.report = lambda p, msg: job.cancel() if p >= 9 else None
        try:
            render(job, m, Output(), clips, target)
            raise AssertionError("cancel failed")
        except Cancelled:
            pass
        assert target.stat().st_size == size and not job.procs
        try:
            render(Job(), m, Output(), clips, f)
            raise AssertionError("source overwrite")
        except ValueError:
            pass
        print("cancel, no overwrite OK", flush=True)
        for interval in [80, 1021, 3000]:
            c = Clip(0, 4, interval=interval, repeat=1500, grain=240, echo=88, reverse=100)
            dsp = Stereo(c)
            for start in range(0, SR * 4, 19001):
                chunk = dsp.process(np.full((19001, 2), 0.12, "float32"), start, 4 * SR)
                assert np.isfinite(chunk).all()
        print("audio extremes OK", flush=True)


if __name__ == "__main__":
    test()

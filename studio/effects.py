"""Datamosh, tape transport and stereo DSP. Nothing here changes the timeline length."""

from fractions import Fraction

import av
import numpy as np

SR = 48000


def envelope(age, length, fade):
    """Half-open range. Use seconds for audio and frame numbers for video."""
    if fade <= 0:
        return (age >= 0) * (age < length) * 1.0
    ramp = np.minimum(age, length - age) / min(fade, length / 2)
    x = np.clip(ramp, 0, 1)
    return x * x * (3 - 2 * x)


def planes(img):
    h, w = img.shape[0] * 2 // 3, img.shape[1]
    return img[:h], *img[h:].reshape(2, h // 2, w // 2)


def resize(frame, w, h):
    if frame.shape == (h * 3 // 2, w):
        return frame
    return (
        av.VideoFrame.from_ndarray(frame, format="yuv420p")
        .reformat(width=w, height=h, format="yuv420p")
        .to_ndarray()
    )


def mix(dry, wet, k):
    if k >= 0.99999:
        return wet
    if k <= 0.00001:
        return dry
    # Fixed point keeps large float arrays out of the hot path.
    a = round(k * 256)
    return ((dry.astype(np.uint16) * (256 - a) + wet.astype(np.uint16) * a + 128) >> 8).astype("uint8")


class Motion:
    """An isolated pair of MPEG-4 Part 2 reference chains per timeline range."""

    def __init__(self, w, h, fps, c):
        self.c = c
        self.fps = float(fps)
        self.w = max(32, round(w / c.scale / 2) * 2)
        self.h = max(32, round(h / c.scale / 2) * 2)
        self.enc = e = av.CodecContext.create("mpeg4", "w")
        e.width, e.height = self.w, self.h
        e.pix_fmt = "yuv420p"
        e.time_base = Fraction(1, 1) / Fraction(fps).limit_denominator(min(1001, int(65000 / self.fps)))
        e.max_b_frames = 0
        e.thread_count = 3
        self.period = max(2, round(self.fps * c.interval / 1000))
        self.length = min(self.period - 1, round(self.fps * c.repeat / 1000))
        self.repair = round(c.recover * self.fps / 1000)
        e.gop_size = self.period * 2 + 4
        e.bit_rate = max(400000, int(self.w * self.h * self.fps * 0.43))
        e.options = {"sc_threshold": "1000000000", "qmin": "3", "qmax": "9"}
        e.open()
        self.dec = av.CodecContext.create("mpeg4", "r")
        self.dec.thread_count = 1
        self.last = None
        self.p = None
        self.hold = 0
        self.prev = None
        self.blockref = None
        self.rng = np.random.default_rng(328)
        self.packets = 0

    def encode(self, frame, key):
        vf = av.VideoFrame.from_ndarray(frame, format="yuv420p")
        vf.pts = self.packets
        vf.time_base = self.enc.time_base
        vf.pict_type = av.video.frame.PictureType.I if key else av.video.frame.PictureType.P
        self.packets += 1
        return self.enc.encode(vf)[0]

    def process(self, clean, previous, n):
        c = self.c
        img = resize(clean, self.w, self.h)
        if n == 0 and previous is not None:
            # Load the actual last clean frame as the decoder's reference.
            pkt = self.encode(resize(previous, self.w, self.h), True)
            self.last = self.dec.decode(pkt)[0].to_ndarray()
        reset = n > 0 and self.repair and n % self.repair == 0
        phase = (n % self.repair if self.repair else n) % self.period
        pkt = self.encode(img, phase == 0 or bool(reset))
        if self.last is None or reset:
            self.p = None
            self.hold = 0
            self.prev = None
            self.blockref = None
        elif pkt.is_keyframe:
            # Withhold the refresh. Future residuals now land on the wrong image.
            pkt = None
            self.hold = 0
        elif phase == 1:
            self.p = bytes(pkt)
            self.hold = self.length
        elif self.p and self.hold > 0:
            # Bloom by decoding the same forward prediction multiple times.
            pkt = av.Packet(self.p)
            self.hold -= 1
        if pkt is not None:
            pkt.pts = pkt.dts = self.packets - 1
            frames = self.dec.decode(pkt)
            if frames:
                self.last = frames[0].to_ndarray()
        result = self.last.copy()
        if c.blocks:
            if self.blockref is None:
                self.blockref = result.copy()
            y, u, v = planes(result)
            ry, ru, rv = planes(self.blockref)
            if self.blockref is not None and (phase == 0 or not hasattr(self, "mask")):
                k = self.rng.random(((self.h + 15) // 16, (self.w + 15) // 16))
                self.mask = (k < c.blocks * 0.008).repeat(8, 0).repeat(8, 1)[: self.h // 2, : self.w // 2]
                self.bigmask = self.mask.repeat(2, 0).repeat(2, 1)
            for dst, ref, mask in ((y, ry, self.bigmask), (u, ru, self.mask), (v, rv, self.mask)):
                np.copyto(dst, ref, where=mask)
            if phase == self.period - 1:
                self.blockref = self.last.copy()
        if c.trail:
            if self.prev is not None:
                result = mix(result, self.prev, (c.trail / 100) ** (30 / self.fps))
            self.prev = result.copy()
        if c.shift:
            _, u, v = planes(result)
            delta = max(1, round(self.w * 0.00026 * c.shift * (1 + 0.45 * np.sin(n * 9 / self.fps))))
            u[:] = np.roll(u, delta, axis=1)
            v[:] = np.roll(v, -delta, axis=1)
        return resize(result, clean.shape[1], clean.shape[0] * 2 // 3)


class Tape:
    """Model line timing at tape resolution. Scale defects with the signal."""

    def __init__(self, w, h, fps, c):
        self.c = c
        self.fps = float(fps)
        ratio = min(1.0, 576 / h, 1024 / w)
        self.w = max(16, round(w * ratio / 2) * 2)
        self.h = max(16, round(h * ratio / 2) * 2)
        self.rng = np.random.default_rng(1994)
        self.prev = None

    def process(self, clean, previous, n):
        cfg = self.c
        h, w = self.h, self.w
        rng = self.rng
        frame = resize(clean, w, h)
        # Different horizontal bandwidths for luma and chroma.
        y, u, v = planes(frame)
        out = np.empty_like(frame)
        yo, uo, vo = planes(out)
        t = n / self.fps
        lines = np.arange(h)
        skew = cfg.skew * 0.49 * (1 + 0.37 * np.sin(t * 7)) * np.exp(-lines / max(1, 0.035 * h))
        head = (lines >= h - (0.023 * h + 2 * np.sin(t * 10)) * cfg.head / 100) * cfg.head / 100
        band = (
            cfg.tracking
            / 100
            * np.exp(
                -(
                    (
                        (lines - h * ((0.34 * t + 0.12 + 0.02 * np.sin(9 * t)) % 1))
                        / (3 + 0.22 * cfg.tracking)
                    )
                    ** 2
                )
            )
        )
        band *= 0.2 + 0.8 * (0.5 + 0.5 * np.cos(4.7 * t)) ** 2
        knots = np.arange(0, h + 17, 17)
        drift = np.interp(lines, knots, rng.normal(size=len(knots)))
        shift = (
            cfg.jitter * 0.02 * (drift + np.sin(t * 6 + lines / 66))
            + skew
            + band * rng.normal(17, 21, h)
            + head * rng.normal(-32, 14, h)
        )
        ix = (np.arange(w)[None, :] - np.rint(shift[:, None]).astype(int)).clip(0, w - 1)

        def lowpass(im, r):
            if r <= 0:
                return im
            pad = np.pad(im, ((0, 0), (r + 1, r)), mode="edge")
            sums = pad.cumsum(axis=1, dtype=np.int32)
            return (sums[:, 2 * r + 1 :] - sums[:, : -2 * r - 1]) // (2 * r + 1)

        lum = lowpass(y, round(cfg.soft * w / 21000))[lines[:, None], ix].astype("float32")
        if self.prev is not None and cfg.weave:
            lum[1::2] += cfg.weave * 0.01 * (self.prev[1::2] - lum[1::2])
        self.prev = y.copy()
        lum += (
            rng.standard_normal((h, w), dtype="float32")
            * (cfg.noise * 0.088 + band * 51 + head * 46)[:, None]
        )
        for _ in range(rng.poisson(9 * (cfg.dropout / 100) ** 2)):
            row, x = rng.integers([2, 0], [h, w])
            end = min(w, x + rng.integers(10, 150))
            if rng.random() < 0.33:
                lum[row, x:end] = lum[row - 2, x:end]
            else:
                lum[row, x:end] = rng.normal(203, 21, end - x)
                lum[row, end : end + 9] *= 0.45
        yo[:] = lum.clip(16, 235)
        for k, plane, dest in [(1, u, uo), (2, v, vo)]:
            dx = round(cfg.bleed * 0.01 * (3 + k + np.sin(t * 4)))
            cc = lowpass(plane, round(cfg.bleed * 0.07))[
                lines[::2, None] // 2, (ix[::2, ::2] // 2 - dx).clip(0, w // 2 - 1)
            ]
            color = (cc.astype("float32") - 128) * (1 - 0.84 * np.maximum(band, head)[::2, None])
            color += np.repeat(rng.normal(0, cfg.noise * 0.058, (h // 2, (w + 15) // 16)), 8, axis=1)[
                :, : w // 2
            ]
            dest[:] = (color + 128).clip(16, 240)
        return resize(out, clean.shape[1], clean.shape[0] * 2 // 3)


class Stereo:
    """Streaming resynthesis. Each burst reads only the current span and its own history."""

    def __init__(self, c):
        self.c = c
        self.history = np.zeros((SR * 3, 2), dtype=np.float32)
        self.rng = np.random.default_rng(845)

    def process(self, x, offset, length):
        c = self.c
        if not c.sound:
            return x
        z = np.concatenate((self.history, x))
        self.history = z[-SR * 3 :].copy()
        n = np.arange(len(x))
        idx = n + SR * 3
        pos = offset + n
        t = pos / SR
        if c.style >= 4:
            delay = c.wow * 0.01 * (136 + 110 * np.sin(t * 5.34) + 14 * np.sin(t * 44))
            read = idx - delay
            left = read.astype(int)
            frac = (read - left)[:, None]
            y = z[left] * (1 - frac) + z[np.minimum(left + 1, len(z) - 1)] * frac
            width = 1 + round(10 * c.muffle / 100)
            buf = np.concatenate((z[SR * 3 - 16 : SR * 3], y))
            sums = buf.cumsum(axis=0, dtype=np.float64)
            y = (sums[16:] - sums[16 - width : -width]) / width
            y += self.rng.normal(0, 0.0036 * c.hiss / 100, y.shape)
            y *= (1 - c.tracking * 0.006 * np.exp(-(((t % 3.8 - 0.15) / 0.035) ** 2)))[:, None]
        else:
            cycle = max(1, round(SR * c.interval / 1000))
            size = min(cycle // 2, round(SR * c.grain / 1000))
            phase = pos % cycle
            blast = min(cycle, max(2 * size, round(c.repeat * SR * 0.0014)))
            # Hold the first grain of this pulse, with a short crossfade on every wrap.
            rep = phase % size
            anchor = idx - phase
            read = np.maximum(0, anchor + rep)
            f = np.minimum(1, rep / max(1, min(110, size // 6)))[:, None]
            held = z[read] * f + z[np.clip(anchor + size - 1, 0, len(z) - 1)] * (1 - f)
            if c.reverse:
                rev = z[np.clip(anchor + size - 1 - rep, 0, len(z) - 1)]
                held += (rev - held) * (c.reverse * 0.01)
            pulse = envelope(phase - size, blast - size, 120)[:, None]
            y = x + (held - x) * (pulse * c.stutter * 0.01)
            if c.crush:
                step = 1 + round(16 * (c.crush / 100) ** 2)
                levels = 2 ** round(15 - c.crush * 0.1)
                quantized = np.rint(y[np.maximum(0, n - pos % step)] * levels) / levels
                y += (quantized - y) * (c.crush * 0.01)
            if c.echo:
                lag = min(SR // 3, max(1, cycle // 3))
                y = y * (1 - 0.003 * c.echo) + c.echo * 0.005 * (
                    z[idx - lag] + 0.57 * z[idx - lag * 2] + 0.32 * z[idx - lag * 3]
                )
            if c.gate:
                gate = envelope(phase - (cycle * 0.77), cycle * 0.21, 130)
                y *= (1 - gate * c.gate * 0.01)[:, None]
        # At least 2 ms of anti-click smoothing, even on hard video cuts.
        k = envelope(pos, length, max(96, c.fade * SR / 1000))[:, None] * (c.sound / 100)
        return x + k * (y - x)

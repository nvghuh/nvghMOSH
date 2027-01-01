"""Project data, timing and preset defaults. All times are in seconds."""

import json
import math
import os
from dataclasses import asdict, dataclass, replace
from pathlib import Path

NAMES = ("Datamosh", "Bloom", "Осколки", "Шлейф", "Кассета", "Срыв VHS")
COLORS = ("#b9fa64", "#b69bff", "#ff977a", "#69dce9", "#ffcb65", "#ff82b4")
ASPECT = ("Исходный", "4:3  ·  обрезать", "4:3  ·  с полями")
SIZES = ("Как в исходнике", "До 1080p", "До 720p", "До 540p")
RATES = ("Исходная", "60", "30", "25", "24")
QUALITY = ("Высокое", "Максимальное", "Черновик")


@dataclass
class Clip:
    start: float
    end: float
    style: int = 0
    enabled: bool = True
    donor: float = -1.0
    amount: int = 100
    fade: int = 60
    interval: int = 540
    repeat: int = 105
    recover: int = 2700
    scale: int = 2
    shift: int = 7
    blocks: int = 0
    trail: int = 0
    sound: int = 76
    stutter: int = 78
    grain: int = 54
    crush: int = 40
    echo: int = 21
    reverse: int = 0
    gate: int = 15
    tracking: int = 30
    noise: int = 27
    jitter: int = 19
    bleed: int = 44
    skew: int = 20
    head: int = 28
    dropout: int = 20
    soft: int = 47
    weave: int = 28
    wow: int = 40
    hiss: int = 28
    muffle: int = 48

    def change(self, index):
        return replace(Clip(self.start, self.end), style=index, enabled=self.enabled, **PRESETS[index])

    def copy(self):
        return replace(self)


PRESETS = [
    {},
    {
        "interval": 485,
        "repeat": 325,
        "recover": 3400,
        "shift": 12,
        "trail": 12,
        "stutter": 95,
        "grain": 38,
        "crush": 30,
        "echo": 44,
        "reverse": 18,
        "gate": 6,
        "fade": 35,
    },
    {
        "interval": 305,
        "repeat": 84,
        "recover": 1300,
        "scale": 3,
        "shift": 28,
        "blocks": 75,
        "gate": 66,
        "grain": 25,
        "crush": 80,
        "stutter": 90,
        "echo": 12,
        "reverse": 25,
        "sound": 80,
        "fade": 15,
    },
    {
        "interval": 690,
        "repeat": 148,
        "recover": 2000,
        "trail": 87,
        "shift": 22,
        "blocks": 8,
        "echo": 72,
        "reverse": 55,
        "stutter": 47,
        "grain": 115,
        "crush": 12,
        "gate": 0,
        "fade": 250,
    },
    {"sound": 52, "fade": 120},
    {
        "sound": 83,
        "tracking": 98,
        "noise": 87,
        "jitter": 75,
        "bleed": 85,
        "skew": 87,
        "head": 93,
        "dropout": 85,
        "soft": 84,
        "weave": 73,
        "wow": 88,
        "hiss": 75,
        "muffle": 95,
        "fade": 30,
    },
]


@dataclass
class Output:
    aspect: int = 0
    size: int = 1
    fps: int = 0
    quality: int = 0
    volume: int = 0
    encoder: int = 0


def clock(t, fraction=True):
    ms = round(max(0, t) * 1000)
    minutes, s = divmod(ms // 1000, 60)
    hours, m = divmod(minutes, 60)
    return (f"{hours}:" if hours else "") + f"{m:02}:{s:02}" + (f".{ms % 1000:03}" if fraction else "")


def save_project(target, src, regions, settings):
    target = Path(target)
    try:
        relative = os.path.relpath(src, target.parent)
    except ValueError:
        relative = ""
    data = {
        "format": "nvghMOSH-1",
        "source": str(src),
        "relative": relative,
        "spans": [asdict(c) for c in regions],
        "output": asdict(settings),
    }
    # Write beside the project, so a failed save cannot truncate the last good copy.
    import tempfile

    with tempfile.NamedTemporaryFile("w", encoding="utf8", dir=target.parent, delete=False) as f:
        dest = Path(f.name)
        json.dump(data, f, ensure_ascii=False, indent=2)
    try:
        os.replace(dest, target)
    finally:
        dest.unlink(missing_ok=True)


LIMITS = {
    "encoder": (0, 1),
    "style": (0, 5),
    "fade": (0, 2000),
    "interval": (80, 3000),
    "repeat": (0, 1500),
    "recover": (0, 12000),
    "scale": (1, 5),
    "grain": (8, 240),
    "aspect": (0, 2),
    "size": (0, 3),
    "fps": (0, 4),
    "quality": (0, 2),
    "volume": (-24, 18),
}


def load_project(target):
    data = json.loads(Path(target).read_text(encoding="utf8"))
    if data["format"] != "nvghMOSH-1":
        raise ValueError("Неизвестный формат проекта")
    settings = Output(**data["output"])
    regions = [Clip(**c) for c in data["spans"]]
    for obj in [settings, *regions]:
        for key, val in asdict(obj).items():
            if key in ("start", "end", "donor"):
                if not isinstance(val, (float, int)) or not math.isfinite(val):
                    raise ValueError("Неверное время")
            elif key == "enabled":
                if type(val) != bool:
                    raise ValueError("Неверное состояние участка")
            else:
                lo, hi = LIMITS.get(key, (0, 100))
                if type(val) != int or not lo <= val <= hi:
                    raise ValueError("Недопустимый параметр " + key)
    prev = 0
    regions.sort(key=lambda c: c.start)
    for c in regions:
        if c.donor < 0 and c.donor != -1:
            raise ValueError("Неверная позиция опорного кадра")
        if c.start < prev or c.start >= c.end:
            raise ValueError("Проверь границы участков")
        prev = c.end
    path = Path(data["source"])
    if data.get("relative"):
        local = (Path(target).parent / data["relative"]).resolve()
        if local.is_file():
            path = local
    return path, regions, settings

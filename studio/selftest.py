"""Exercise the actual editor in a window that is not mapped to the desktop."""

import tempfile
import time
import traceback
from pathlib import Path

from engine import Job, probe
from inspector import ExportDialog
from model import load_project
from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from widgets import logo


def run_test(window, app, folder):
    def wait_for(condition, timeout=24):
        start = time.monotonic()
        while not condition():
            app.processEvents()
            time.sleep(0.015)
            if errors or time.monotonic() - start > timeout:
                raise RuntimeError(
                    str(
                        errors
                        or [
                            "Timeout",
                            window.notice.text(),
                            window.screen.status,
                            window.player.mediaStatus(),
                            list(window.jobs),
                            window.screen.img.isNull(),
                        ]
                    )
                )
        QTest.qWait(85)

    errors = []
    window.error = lambda text: errors.append(str(text))
    window.setAttribute(Qt.WA_DontShowOnScreen)
    window.show()
    w = window
    assert not w.windowIcon().isNull()
    assert w.windowIcon().pixmap(32, 32).toImage().size() == logo(32).size()
    window_icon = w.windowIcon().pixmap(128, 128).toImage()
    assert window_icon.pixelColor(10, 20) == logo(128).pixelColor(10, 20)
    tmp = folder
    src = tmp / "проверка с пробелами.mp4"
    Job().call(
        [
            "-f",
            "lavfi",
            "-i",
            "testsrc2=s=640x360:r=30:d=4",
            "-f",
            "lavfi",
            "-i",
            "sine=f=430:d=4",
            "-c:v",
            "libx264",
            "-c:a",
            "aac",
            src,
        ]
    )
    w.load(src)
    w.audio_out.setMuted(True)
    wait_for(lambda: w.media and not w.jobs and not w.screen.img.isNull())
    assert len(w.timeline.thumbs) > 4 and w.timeline.wave is not None
    t = w.timeline

    def drag(a, b):
        x1, x2 = round(t.x(a)), round(t.x(b))
        y = t.fx + 19
        QTest.mousePress(t, Qt.LeftButton, pos=QPoint(x1, y))
        QTest.mouseMove(t, QPoint(x2, y))
        QTest.mouseRelease(t, Qt.LeftButton, pos=QPoint(x2, y))

    drag(0.3, 1.3)
    assert len(w.regions) == 1
    w.panel.styles[1].click()
    assert w.regions[0].style == 1
    w.panel.audio.click()
    w.panel.controls["grain"].num.setValue(88)
    assert w.regions[0].grain == 88
    w.panel.video.click()
    drag(1.3, 1.6)
    assert abs(w.regions[0].end - 1.6) < 0.04
    drag(2, 3.8)
    w.panel.styles[5].click()
    assert len(w.regions) == 2
    w.remove()
    w.undo(False)
    assert len(w.regions) == 2 and w.regions[-1].style == 5
    w.select(0)
    w.seek(2.4)
    app.processEvents()
    w.panel.pick.click()
    assert abs(w.current().donor - 2.4) < 0.035
    w.panel.preview_btn.click()
    wait_for(lambda: w.preview_range and w.player.isPlaying() and w.player.position() > 80)
    assert w.preview_cache[1][0].is_file()
    w.original()
    w.all_btn.click()
    wait_for(lambda: w.preview_range and w.player.isPlaying())
    assert w.preview_range == (0.0, 4.0)
    w.original()
    w.project = tmp / "проверка.nmosh"
    assert w.save()
    assert load_project(w.project) == (src, w.regions, w.settings)
    dialog = ExportDialog(w, w.settings, w.media)
    dialog.fields["aspect"].setCurrentIndex(1)
    w.settings = dialog.settings()
    dialog.close()
    target = tmp / "результат.mp4"
    w.export_to(target)
    wait_for(lambda: w.last_result == target)
    out = probe(target)
    assert (out.width, out.height) == (480, 360) and out.audio and abs(out.duration - 4) < 0.02
    assert not errors, errors
    w.dirty = False
    w.close()
    app.processEvents()


def check(window, app):
    log = Path(tempfile.gettempdir()) / "nvghMOSH-test.txt"
    log.write_text("Running", encoding="utf8")
    try:
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
            run_test(window, app, Path(d).resolve())
        log.write_text(
            "PASS: artwork, load, playback, waveform, timeline, audio controls, undo, donor, range and full preview, project, export, 4:3",
            encoding="utf8",
        )
        return 0
    except Exception:  # noqa: BLE001 - record exceptions even in a windowed frozen build
        log.write_text(traceback.format_exc(), encoding="utf8")
        window.dirty = False
        for task, _, _ in list(window.tasks.values()):
            task.job.cancel()
            task.wait()
        window.closing = True
        window.close()
        return 1

"""nvghMOSH desktop editor. Run python studio/app.py [video or project]."""

import contextlib
import logging
import math
import os
import shutil
import sys
import tempfile
import time
import traceback
import uuid
from logging.handlers import RotatingFileHandler
from pathlib import Path

os.environ.setdefault("QT_MEDIA_BACKEND", "ffmpeg")
os.environ.setdefault("QT_LOGGING_RULES", "qt.multimedia.ffmpeg.*=false")
from engine import Cancelled, Job, browse_media, needs_proxy, probe, render
from inspector import ExportDialog, Inspector
from model import NAMES, Clip, Output, clock, load_project, save_project
from PySide6.QtCore import QStandardPaths, Qt, QThread, QTimer, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QIcon, QImage, QKeySequence, QPixmap, QShortcut
from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer, QVideoSink
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QFileDialog,
    QLabel,
    QMainWindow,
    QMessageBox,
    QProgressBar,
    QSizePolicy,
    QStackedWidget,
    QWidget,
)
from timeline import Timeline
from widgets import CENTER, MUTED, STYLE, Landing, Monitor, Slider, box, btn, frame, icon, label, logo

VIDEO = (
    "Видео (*.mov *.mp4 *.mkv *.webm *.avi *.m4v *.mts *.m2ts *.mpg *.mpeg *.ts *.wmv *.3gp *.flv *.mxf)"
)
PROJECT = "Проект nvghMOSH (*.nmosh)"
TITLE = "nvghMOSH"
logger = logging.getLogger("studio")


class Task(QThread):
    progress = Signal(int, int, str)
    event = Signal(int, str, object)
    done = Signal(int, object, str)

    def __init__(self, parent, number, fn):
        super().__init__(parent)
        self.number = number
        self.job = Job(lambda p, s: self.progress.emit(number, p, s))
        self.fn = fn

    def run(self):
        try:
            result = self.fn(self.job, lambda k, v: self.event.emit(self.number, k, v))
            self.job.check()
            self.done.emit(self.number, result, "")
        except BaseException as e:
            if self.job.stop.is_set() or isinstance(e, Cancelled):
                self.done.emit(self.number, None, "cancelled")
            else:
                logger.exception("Processing error")
                self.done.emit(self.number, None, str(e) or type(e).__name__)


class Window(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(TITLE)
        self.setWindowIcon(QIcon(QPixmap.fromImage(logo(128))))
        self.setAcceptDrops(True)
        self.setMinimumSize(978, 685)
        area = QApplication.primaryScreen().availableGeometry()
        self.resize(min(1430, area.width() - 45), min(920, area.height() - 64))
        self.media = None
        self.settings = Output()
        self.template = Clip(0, 2)
        self.regions = []
        self.selected = -1
        self.dirty = False
        self.project = None
        self.history = []
        self.future = []
        self.saved = None
        self.last_edit = None
        self.counter = 0
        self.tasks = {}
        self.jobs = {}
        self.work = Path(tempfile.mkdtemp(prefix="nvghMOSH-"))
        self.video_source = None
        self.preview_range = None
        self.preview_cache = None
        self.current_file = None
        self.resume_at = None
        self.closing = False
        self.pending_load = None
        self.last_result = None
        self.audio_out = QAudioOutput(self)
        self.audio_out.setVolume(0.78)
        self.player = QMediaPlayer(self)
        self.player.setAudioOutput(self.audio_out)
        self.sink = QVideoSink(self)
        self.player.setVideoSink(self.sink)
        self.player.positionChanged.connect(self.playhead)
        self.player.mediaStatusChanged.connect(self.status)
        self.player.playbackStateChanged.connect(self.play_icon)
        self.player.errorOccurred.connect(self.media_error)
        self.build()
        self.shortcuts()
        self.sink.videoFrameChanged.connect(self.screen.video)
        self.show_page(False)
        self.notimer = QTimer(self)
        self.notimer.setSingleShot(True)
        self.notimer.timeout.connect(self.hint)
        self.refresh_timer = QTimer(self)
        self.refresh_timer.setSingleShot(True)
        self.refresh_timer.timeout.connect(self.scrub)

    def build(self):
        root = QWidget()
        self.setCentralWidget(root)
        base = box(root, True, 0, 0)
        bar = frame("bar")
        bar.setFixedHeight(64)
        top = box(bar, space=9)
        top.setContentsMargins(19, 0, 19, 0)
        brand = QLabel()
        brand.setPixmap(
            QPixmap.fromImage(logo(96)).scaled(34, 34, Qt.KeepAspectRatio, Qt.SmoothTransformation)
        )
        top.addWidget(brand)
        top.addWidget(label("nvghMOSH", 20, "#f1f3f5", 700))
        top.addSpacing(15)
        self.file = label("Редактор видео и звука", 13, MUTED)
        self.file.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        top.addWidget(self.file, 1)
        self.help_btn = btn("", "help", "Подсказки и клавиши   ·   F1", "flat")
        self.help_btn.clicked.connect(self.help)
        top.addWidget(self.help_btn)
        self.opener = btn("  Открыть", "open", "Открыть файл или проект   ·   Ctrl + O")
        self.opener.clicked.connect(lambda: self.choose_file())
        self.save_btn = btn("  Проект", "save", "Сохранить проект   ·   Ctrl + S")
        self.save_btn.clicked.connect(lambda: self.save())
        self.export_btn = btn(
            "  Экспорт MP4", "export", "Настроить и сохранить видео   ·   Ctrl + E", "primary", 36
        )
        self.export_btn.clicked.connect(self.export)
        for b in (self.opener, self.save_btn, self.export_btn):
            top.addWidget(b)
        base.addWidget(bar)
        self.pages = QStackedWidget()
        self.landing = Landing()
        self.landing.open.clicked.connect(lambda: self.choose_file())
        self.landing.project.clicked.connect(lambda: self.choose_file(True))
        cover = QWidget()
        outer = box(cover, True, 26, 10)
        outer.addWidget(self.landing, 1)
        self.coverstatus = label("Видео обрабатывается локально на этом компьютере", 13, MUTED)
        outer.addWidget(self.coverstatus, 0, CENTER)
        self.pages.addWidget(cover)
        self.editor = QWidget()
        layout = box(self.editor, True, 12, 10)
        stage = box(space=11)
        monitor = frame()
        preview = box(monitor, True, 0, 0)
        title = box(space=10)
        title.setContentsMargins(14, 7, 12, 7)
        self.mode = label("Исходник", 13, "#eaedf2", 650)
        self.info = label("", 12, MUTED, 500, True)
        self.mode_toggle = btn("К исходнику", "back", "Вернуться к исходнику   ·   Esc", "", 28)
        self.mode_toggle.clicked.connect(lambda: self.original())
        self.mode_toggle.hide()
        self.all_btn = btn(
            "  Все эффекты", "preview", "Собрать и проиграть все участки   ·   Shift + P", "", 28
        )
        self.all_btn.clicked.connect(lambda: self.preview(True))
        self.settings_btn = btn("", "settings", "Кадр 4:3, разрешение, частота и громкость", "flat", 28)
        self.settings_btn.clicked.connect(lambda: self.export(True))
        title.addWidget(self.mode)
        title.addStretch()
        title.addWidget(self.info)
        title.addWidget(self.all_btn)
        title.addWidget(self.mode_toggle)
        title.addWidget(self.settings_btn)
        preview.addLayout(title)
        self.screen = Monitor()
        self.screen.clicked.connect(self.play)
        preview.addWidget(self.screen, 1)
        transport = box(space=5)
        transport.setContentsMargins(12, 7, 12, 7)
        self.now = label("00:00.000", 14, "#f4f4f5", 600, True)
        self.total = label("", 13, MUTED, 500, True)
        transport.addWidget(self.now)
        transport.addWidget(self.total)
        transport.addStretch()
        self.prev = btn("", "back", "Назад на кадр   ·   ←", "flat", 32)
        self.play_btn = btn("", "play", "Воспроизведение   ·   Пробел", "primary", 36)
        self.nxt = btn("", "next", "Вперёд на кадр   ·   →", "flat", 32)
        self.prev.clicked.connect(lambda: self.step(-1))
        self.nxt.clicked.connect(lambda: self.step(1))
        self.play_btn.clicked.connect(self.play)
        self.play_btn.setStyleSheet("padding:0px;border-radius:18px;")
        for b in (self.prev, self.play_btn, self.nxt):
            transport.addWidget(b)
        transport.addStretch()
        self.mute = btn("", "sound", "Выключить звук при просмотре   ·   M", "flat", 32)
        self.mute.clicked.connect(self.mute_toggle)
        self.volume = Slider(Qt.Horizontal)
        self.volume.setRange(0, 100)
        self.volume.setValue(78)
        self.volume.setFixedWidth(91)
        self.volume.setToolTip("Громкость проигрывателя. Громкость файла меняется при экспорте.")
        self.volume.valueChanged.connect(self.volume_changed)
        transport.addWidget(self.mute)
        transport.addWidget(self.volume)
        preview.addLayout(transport)
        stage.addWidget(monitor, 1)
        self.panel = Inspector()
        self.panel.style_changed.connect(self.style_changed)
        self.panel.param.connect(self.param_changed)
        self.panel.times.connect(self.time_changed)
        self.panel.preview.connect(self.preview)
        self.panel.donor.connect(self.donor)
        self.panel.toggle.connect(self.enabled_change)
        stage.addWidget(self.panel)
        layout.addLayout(stage, 1)
        track = frame()
        rack = box(track, True, 5, 0)
        toolbar = box(space=5)
        toolbar.setContentsMargins(5, 2, 6, 2)
        self.add = btn("  Участок", "plus", "Добавить участок с текущей позиции   ·   A", "ghost", 32)
        self.add.clicked.connect(self.add_current)
        self.copy_btn = btn("", "copy", "Дублировать   ·   Ctrl + D", "flat", 31)
        self.copy_btn.clicked.connect(self.duplicate)
        self.del_btn = btn("", "delete", "Удалить   ·   Delete", "flat", 31)
        self.del_btn.clicked.connect(self.remove)
        self.undo_btn = btn("", "undo", "Отменить   ·   Ctrl + Z", "flat", 31)
        self.undo_btn.clicked.connect(lambda: self.undo(False))
        self.redo_btn = btn("", "redo", "Повторить   ·   Ctrl + Y", "flat", 31)
        self.redo_btn.clicked.connect(lambda: self.undo(True))
        for b in (self.add, self.copy_btn, self.del_btn, self.undo_btn, self.redo_btn):
            toolbar.addWidget(b)
        self.count = label("", 12, MUTED)
        toolbar.addSpacing(10)
        toolbar.addWidget(self.count)
        toolbar.addStretch()
        self.mark_in = btn("I   Начало", tip="Поставить начальную метку   ·   I", style="flat", height=30)
        self.mark_out = btn(
            "O   Конец", tip="Создать участок до текущего кадра   ·   O", style="flat", height=30
        )
        self.mark_in.clicked.connect(self.set_in)
        self.mark_out.clicked.connect(self.set_out)
        toolbar.addWidget(self.mark_in)
        toolbar.addWidget(self.mark_out)
        toolbar.addSpacing(14)
        self.timeline = Timeline()
        self.timeline.setFixedHeight(186 if self.height() > 810 else 155)
        self.timeline.seek.connect(self.seek)
        self.timeline.pick.connect(self.select)
        self.timeline.edit.connect(self.remember)
        self.timeline.edited.connect(self.edges)
        self.timeline.create.connect(self.create)
        self.timeline.zoomed.connect(self.zoom_update)
        self.zoomlabel = label("1×", 12, MUTED, 500, True)
        for key, amount, title in [
            ("minus", 1 / 1.6, "Уменьшить"),
            ("plus", 1.6, "Увеличить"),
            ("fit", 0, "Весь ролик"),
        ]:
            b = btn("", key, title, "flat", 29)
            b.clicked.connect(lambda checked=False, f=amount: self.timeline.magnify(f))
            toolbar.addWidget(b)
            if key == "minus":
                toolbar.addWidget(self.zoomlabel)
        rack.addLayout(toolbar)
        rack.addWidget(self.timeline)
        layout.addWidget(track)
        self.pages.addWidget(self.editor)
        base.addWidget(self.pages, 1)
        self.footer = QWidget()
        self.footer.setFixedHeight(38)
        foot = box(self.footer, space=11)
        foot.setContentsMargins(20, 0, 16, 6)
        self.notice = label("", 12, "#b3b8c2")
        self.notice.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        foot.addWidget(self.notice, 1)
        self.progress = QProgressBar()
        self.progress.setFixedSize(210, 5)
        self.progress.setTextVisible(False)
        foot.addWidget(self.progress)
        self.cancel = btn("Отмена", style="flat", height=29)
        self.cancel.clicked.connect(self.stop_render)
        foot.addWidget(self.cancel)
        self.open_file = btn("Открыть MP4", "play", style="flat", height=29)
        self.open_file.clicked.connect(lambda: self.reveal(False))
        self.open_dir = btn("Папка", "open", style="flat", height=29)
        self.open_dir.clicked.connect(lambda: self.reveal(True))
        for b in [self.open_file, self.open_dir]:
            foot.addWidget(b)
            b.hide()
        self.cancel.hide()
        self.progress.hide()
        base.addWidget(self.footer)

    def shortcuts(self):
        keys = {
            "Ctrl+O": self.choose_file,
            "Ctrl+S": self.save,
            "Ctrl+Shift+S": lambda: self.save(True),
            "Ctrl+E": self.export,
            "Space": self.play,
            "Left": lambda: self.step(-1),
            "Right": lambda: self.step(1),
            "Shift+Left": lambda: self.step(-10),
            "Shift+Right": lambda: self.step(10),
            "Shift+P": lambda: self.preview(True),
            "I": self.set_in,
            "O": self.set_out,
            "A": self.add_current,
            "P": self.preview,
            "Delete": self.remove,
            "Ctrl+D": self.duplicate,
            "Ctrl+Z": lambda: self.undo(False),
            "Ctrl+Y": lambda: self.undo(True),
            "Ctrl+Shift+Z": lambda: self.undo(True),
            "M": self.mute_toggle,
            "Escape": self.escape,
            "F1": self.help,
            "Home": lambda: self.seek(0),
            "End": lambda: self.seek(self.media.duration),
        }
        for ru, eng in [
            ("Ш", "I"),
            ("Щ", "O"),
            ("Ф", "A"),
            ("З", "P"),
            ("Ь", "M"),
            ("Ctrl+Я", "Ctrl+Z"),
            ("Ctrl+Ы", "Ctrl+S"),
            ("Ctrl+У", "Ctrl+E"),
            ("Ctrl+Щ", "Ctrl+O"),
            ("Ctrl+В", "Ctrl+D"),
            ("Shift+З", "Shift+P"),
        ]:
            keys[ru] = keys[eng]
        for key, fn in keys.items():
            cut = QShortcut(QKeySequence(key), self)
            cut.activated.connect(lambda action=fn, k=key: self.key(k, action))

    def key(self, key, fn):
        if key == "F1":
            fn()
        elif key == "Escape":
            self.escape()
        elif "main" not in self.jobs and (self.media or key == "Ctrl+O"):
            fn()

    def task(self, kind, fn, callback):
        self.stop(kind)
        self.counter += 1
        task = Task(self, self.counter, fn)
        self.tasks[self.counter] = (task, kind, callback)
        self.jobs[kind] = task
        task.progress.connect(self.job_progress)
        task.event.connect(self.event_received)
        task.done.connect(self.job_finished)
        task.start()

    def stop(self, kind):
        if kind in self.jobs:
            self.jobs.pop(kind).job.cancel()

    def job_progress(self, number, value, stage):
        if number not in self.tasks:
            return
        t, kind, _ = self.tasks[number]
        if self.jobs.get(kind) is not t or self.closing:
            return
        if kind == "main":
            self.notice.setText(f"{stage}   ·   {value}%")
            self.progress.setValue(value)
        elif kind == "browse" and not self.preview_range and not self.video_source:
            self.screen.status = f"Подготовка видео  ·  {value}%"
            self.screen.update()

    def event_received(self, number, name, data):
        if number not in self.tasks or self.closing:
            return
        t, kind, _ = self.tasks[number]
        if self.jobs.get(kind) is not t:
            return
        if name == "poster" and not self.preview_range:
            h, w = data.shape[:2]
            self.screen.img = QImage(data.data, w, h, data.strides[0], QImage.Format_RGB888).copy()
            self.screen.status = "Подготовка видео…"
            self.screen.update()
        elif name == "proxy":
            self.video_source = data
            if not self.preview_range:
                self.set_source(data, self.timeline.pos, False)
        elif name == "wave":
            self.timeline.wave = data
        elif name == "thumb":
            i, count, arr = data
            h, w = arr.shape[:2]
            self.timeline.thumbs[i] = QImage(arr.data, w, h, arr.strides[0], QImage.Format_RGB888).copy()
            self.timeline.thumbs["count"] = count
        self.timeline.update()

    def job_finished(self, number, value, error):
        t, kind, callback = self.tasks.pop(number)
        t.wait()
        t.deleteLater()
        if self.jobs.get(kind) is t and not self.closing:
            self.jobs.pop(kind, None)
            if kind == "main":
                self.busy(False)
            if error == "cancelled":
                self.notify("Операция отменена")
            elif error and kind == "browse":
                if not self.video_source:
                    self.video_source = self.media.path
                    self.set_source(self.video_source, self.timeline.pos, False)
                self.notify("Не удалось подготовить миниатюры или копию для просмотра")
            elif error:
                self.hint()
                if self.settings.encoder and kind == "main":
                    error += "\n\nЕсли не доступен AMD AMF, выбери «Процессор» в настройках экспорта."
                self.error(error)
            else:
                callback(value)
        if self.closing and not self.tasks:
            QTimer.singleShot(0, self.close)

    def busy(self, flag):
        self.progress.setValue(0)
        self.progress.setVisible(flag)
        self.cancel.setVisible(flag)
        self.editor.setEnabled(not flag)
        self.landing.setEnabled(not flag)
        self.opener.setEnabled(not flag)
        self.save_btn.setEnabled(not flag)
        self.export_btn.setEnabled(not flag and any(c.enabled for c in self.regions))
        self.footer.setVisible(flag or self.media is not None)
        if flag:
            self.player.pause()
            self.notimer.stop()
            self.notice.setText("Подготовка…")
            self.open_file.hide()
            self.open_dir.hide()

    def stop_render(self):
        if "main" in self.jobs:
            self.jobs["main"].job.cancel()
            self.notice.setText("Отмена…")

    def show_page(self, loaded):
        self.pages.setCurrentIndex(int(loaded))
        for b in [self.opener, self.save_btn, self.export_btn, self.footer]:
            b.setVisible(loaded)

    def notify(self, msg, ms=5500):
        self.notice.setText(msg)
        self.notimer.start(ms)

    def hint(self):
        if "main" not in self.jobs:
            self.notice.setText(
                "Тяни по дорожке «Эффект» для выделения   ·   I / O  границы   ·   P  предпросмотр   ·   Ctrl + колесо  масштаб   ·   F1  помощь"
            )

    def error(self, text):
        QMessageBox.warning(self, TITLE, str(text)[:1300])

    def help(self):
        self.player.pause()
        QMessageBox.information(
            self,
            "Как пользоваться nvghMOSH",
            "Открой видео или перетащи его в окно. Для каждого эффекта протяни мышью по свободной части дорожки «Эффект». Участки не перекрываются.\n\n"
            "Щёлкни по участку для настройки. Его можно переместить или потянуть за край. Для Datamosh поставь курсор на любой кадр и нажми «Опора из текущего кадра», чтобы перенести на него движение.\n\n"
            "Пробел — запуск и пауза. Стрелки — один кадр, с Shift — десять.\nI / O — границы нового участка. A — добавить в позиции курсора.\n"
            "P — зациклить участок со звуком. Shift + P — весь монтаж. Esc — вернуться к исходнику или отменить расчёт.\n"
            "Ctrl + колесо — масштаб. Колесо — прокрутка.\nCtrl + D — копия. Delete — удалить. Ctrl + Z / Y — отменить и повторить.\n\n"
            "Ctrl + S — сохранить проект. Ctrl + Shift + S — сохранить как.\nCtrl + E — экспорт MP4. Файл проекта хранит настройки и путь к видео, сам ролик в него не входит.",
        )

    def choose_file(self, only_project=False):
        self.player.pause()
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Открыть",
            str(self.media.path.parent) if self.media else "",
            PROJECT if only_project else VIDEO + ";;" + PROJECT + ";;Все файлы (*)",
        )
        if path:
            self.load(Path(path))

    def confirm(self):
        if not self.dirty:
            return True
        self.player.pause()
        action = QMessageBox.question(
            self,
            "Несохранённые изменения",
            "Сохранить изменения в проекте?",
            QMessageBox.Save | QMessageBox.Discard | QMessageBox.Cancel,
            QMessageBox.Save,
        )
        return action == QMessageBox.Discard or (action == QMessageBox.Save and self.save())

    def load(self, path):
        if "main" in self.jobs or not self.confirm():
            return
        path = Path(path).absolute()
        project = None
        regions = []
        settings = Output()
        if path.suffix.lower() == ".nmosh":
            project = path
            try:
                path, regions, settings = load_project(project)
            except (OSError, ValueError, TypeError, KeyError, OverflowError, RuntimeError) as e:
                self.error("Не удалось прочитать проект. " + str(e))
                return
            if not path.is_file():
                moved, _ = QFileDialog.getOpenFileName(
                    self, "Укажи перенесённый исходник " + path.name, str(project.parent), VIDEO
                )
                if not moved:
                    return
                path = Path(moved)

        def ready(media):
            if any(c.end > media.duration + 0.0001 or c.donor > media.duration + 0.0001 for c in regions):
                self.error("Длительность видео меньше, чем в проекте")
                return
            self.start_editor(media, regions, settings, project)

        self.busy(True)
        self.task("main", lambda job, send: probe(path), ready)

    def start_editor(self, media, regions, settings, project):
        self.stop("browse")
        self.refresh_timer.stop()
        self.player.stop()
        self.player.setSource(QUrl())
        self.screen.img = QImage()
        self.screen.status = "Загрузка видео…"
        self.screen.update()
        self.media = media
        self.settings = settings
        self.regions = regions
        self.template = Clip(0, min(2, media.duration))
        self.project = project
        self.history.clear()
        self.future.clear()
        self.last_edit = None
        self.timeline.reset(media, self.regions)
        self.preview_range = None
        self.preview_cache = None
        self.video_source = None
        self.current_file = None
        self.resume_at = None
        self.last_result = None
        self.mode_toggle.hide()
        self.all_btn.show()
        self.mode.setText("Исходник")
        self.total.setText("/  " + clock(media.duration))
        self.now.setText(clock(0))
        self.mute.setEnabled(media.audio)
        self.volume.setEnabled(media.audio)
        self.saved = self.snapshot()
        self.show_page(True)
        self.zoom_update()
        self.select(0 if regions else -1)
        self.hint()
        self.file.setText(media.path.name)
        self.file.setToolTip(str(media.path))
        fps = f"{float(media.fps):.3f}".rstrip("0").rstrip(".")
        self.info.setText(
            f"{media.width} × {media.height}   /   {fps} fps" + ("   /   " + media.hdr if media.hdr else "")
        )
        self.folder = self.work / uuid.uuid4().hex
        self.folder.mkdir()
        if not needs_proxy(media):
            self.video_source = media.path
            self.set_source(media.path, 0, False)
        folder = self.folder
        self.task("browse", lambda job, send: browse_media(job, media, folder, send), lambda result: None)

    def save(self, as_new=False):
        if not self.media:
            return False
        path = self.project
        if not path or as_new:
            dest, _ = QFileDialog.getSaveFileName(
                self, "Сохранить проект", str(self.media.path.with_suffix(".nmosh")), PROJECT
            )
            if not dest:
                return False
            path = Path(dest)
            if path.suffix.lower() != ".nmosh":
                self.error("Выбери расширение .nmosh")
                return False
        try:
            if path.resolve() == self.media.path:
                raise ValueError("Выбери другое имя")
            save_project(path, self.media.path, self.regions, self.settings)
        except (OSError, ValueError, RuntimeError) as e:
            self.error(e)
            return False
        self.project = path
        self.saved = self.snapshot()
        self.changed()
        self.notify("Проект сохранён    " + path.name)
        return True

    def snapshot(self):
        return ([c.copy() for c in self.regions], self.selected, self.settings)

    def remember(self, key=None):
        now = time.monotonic()
        if not (key and self.last_edit and self.last_edit[0] == key and now - self.last_edit[1] < 0.5):
            self.history.append(self.snapshot())
            self.history = self.history[-100:]
        self.last_edit = (key, now)
        self.future.clear()

    def undo(self, forward):
        src, dest = (self.future, self.history) if forward else (self.history, self.future)
        if src:
            self.original()
            self.last_edit = None
            dest.append(self.snapshot())
            self.regions, self.selected, self.settings = src.pop()
            self.timeline.regions = self.regions
            self.select(self.selected)

    def changed(self):
        if not self.media:
            return
        self.dirty = self.saved is None or self.regions != self.saved[0] or self.settings != self.saved[2]
        title = self.project.name if self.project else self.media.path.name
        self.setWindowTitle(("* " if self.dirty else "") + title + "  —  " + TITLE)
        self.count.setText("Участки   " + str(len(self.regions)))
        self.del_btn.setEnabled(self.selected >= 0)
        self.copy_btn.setEnabled(self.selected >= 0)
        self.undo_btn.setEnabled(bool(self.history))
        self.redo_btn.setEnabled(bool(self.future))
        self.all_btn.setEnabled(any(c.enabled for c in self.regions))
        self.export_btn.setEnabled(any(c.enabled for c in self.regions) and "main" not in self.jobs)
        self.timeline.update()

    def current(self):
        return self.regions[self.selected] if self.selected >= 0 else self.template

    def select(self, i):
        if self.preview_range and i != self.selected:
            self.original()
        self.timeline.selected = self.selected = i
        self.last_edit = None
        self.panel.sync(i, self.current(), self.media)
        self.changed()

    def edges(self):
        self.original()
        self.panel.times_sync(self.current(), self.media)
        self.changed()

    def time_changed(self, start, t):
        i = self.selected
        if i < 0:
            return
        c = self.current()
        if abs(t - (c.start if start else c.end)) < 0.00051:
            return
        self.remember()
        left = self.regions[i - 1].end if i else 0
        right = self.regions[i + 1].start if i + 1 < len(self.regions) else self.media.duration
        one = min(1 / self.timeline.fps, right - left)
        if start:
            c.start = max(left, min(c.end - one, self.timeline.snap(t)))
        else:
            c.end = min(right, max(c.start + one, self.timeline.snap(t)))
        self.edges()

    def param_changed(self, key, value):
        if self.selected >= 0:
            self.original()
            self.remember((self.selected, key))
        setattr(self.current(), key, value)
        self.changed()

    def style_changed(self, i):
        if self.selected >= 0:
            self.original()
            self.remember()
            self.regions[self.selected] = self.current().change(i)
        else:
            self.template = self.template.change(i)
        self.select(self.selected)

    def donor(self, pick):
        if self.selected < 0:
            return
        t = self.timeline.snap(self.timeline.pos)
        self.original(t)
        self.player.pause()
        self.remember()
        self.current().donor = t if pick else -1.0
        self.select(self.selected)
        self.notify(
            ("Опорный кадр   " + clock(t) + "   ·   P для просмотра")
            if pick
            else "Используется кадр перед участком"
        )

    def enabled_change(self):
        if self.selected >= 0:
            self.original()
            self.remember()
            self.current().enabled = not self.current().enabled
            self.select(self.selected)

    def create(self, a, b, base=None):
        if b - a + 1e-6 < min(self.media.duration, 1 / self.timeline.fps) or any(
            c.start < b - 1e-7 and c.end > a + 1e-7 for c in self.regions
        ):
            self.notify("Для эффекта нужен свободный участок длиной хотя бы в один кадр")
            return
        self.original()
        self.remember()
        clip = (base or self.current()).copy()
        clip.start, clip.end = a, b
        clip.enabled = True
        self.regions.append(clip)
        self.regions.sort(key=lambda c: c.start)
        self.select(self.regions.index(clip))
        self.timeline.cursor_in = None
        self.seek(a)
        self.notify("Участок добавлен   ·   P для просмотра эффекта")

    def next_gap(self, t):
        for c in self.regions:
            if c.start > t:
                return t, c.start
            t = max(t, c.end)
        return t, self.media.duration

    def add_current(self):
        t = self.timeline.snap(self.timeline.pos)
        a, b = self.next_gap(t)
        if b - a < 1 / self.timeline.fps - 1e-6:
            self.notify("Здесь нет свободного места. Выбери другую позицию на таймлайне.")
            return
        self.create(a, min(self.timeline.snap(a + 2), b))

    def duplicate(self):
        if self.selected >= 0:
            c = self.current()
            a, b = self.next_gap(c.end)
            if b - a < c.end - c.start - 1e-6:
                self.notify("После участка недостаточно места для копии")
                return
            self.create(a, min(b, a + c.end - c.start), c)

    def remove(self):
        if self.selected >= 0:
            self.original()
            self.remember()
            del self.regions[self.selected]
            self.select(min(self.selected, len(self.regions) - 1))

    def set_in(self):
        self.timeline.cursor_in = self.timeline.snap(self.timeline.pos)
        self.timeline.update()
        self.notify(
            "Начало   " + clock(self.timeline.cursor_in) + "    ·    O — поставить конец, Esc — сбросить"
        )

    def set_out(self):
        t = self.timeline.cursor_in
        if t is None:
            self.notify("Сначала отметь начало клавишей I")
            return
        self.create(*sorted((t, self.timeline.snap(self.timeline.pos))))

    def zoom_update(self):
        self.zoomlabel.setText(
            f"{self.timeline.zoom:.2g}×" if self.timeline.zoom < 10 else f"{int(self.timeline.zoom)}×"
        )

    def mute_toggle(self):
        self.audio_out.setMuted(not self.audio_out.isMuted())
        self.mute.setIcon(icon("mute" if self.audio_out.isMuted() else "sound"))

    def volume_changed(self, v):
        self.audio_out.setVolume(v / 100)
        if self.audio_out.isMuted():
            self.mute_toggle()

    def set_source(self, path, t, play):
        self.refresh_timer.stop()
        self.player.stop()
        self.current_file = path
        self.screen.status = ""
        self.screen.update()
        self.resume_at = (t, play)
        self.player.setLoops(-1 if self.preview_range else 1)
        self.player.setSource(QUrl.fromLocalFile(str(path)))

    def status(self, status):
        if status == QMediaPlayer.LoadedMedia and self.resume_at is not None:
            t, play = self.resume_at
            self.resume_at = None
            self.player.setPosition(round(t * 1000))
            if play:
                self.player.play()
            else:
                self.player.pause()
        if status == QMediaPlayer.EndOfMedia and self.preview_range:
            self.player.setPosition(0)
            self.player.play()

    def media_error(self, code, description):
        if code != QMediaPlayer.NoError and not self.closing:
            logger.warning("Playback: %s", description)
            self.screen.status = "Проигрыватель не открыл видео"
            self.screen.update()
            self.notify("Не удалось воспроизвести файл. " + description)

    def playhead(self, ms):
        if not self.media or self.resume_at is not None or self.refresh_timer.isActive():
            return
        t = ms / 1000 + (self.preview_range[0] if self.preview_range else 0)
        self.timeline.set_pos(min(t, self.media.duration), self.player.isPlaying())
        self.now.setText(clock(t))

    def play_icon(self, state):
        self.play_btn.setIcon(icon("pause" if state == QMediaPlayer.PlayingState else "play", "#12151a"))

    def play(self):
        if not self.media:
            return
        if not self.current_file:
            self.notify("Готовлю копию для просмотра. Можно уже размечать таймлайн.")
            return
        if self.player.isPlaying():
            self.player.pause()
        else:
            if self.refresh_timer.isActive():
                self.refresh_timer.stop()
                self.scrub()
            if self.player.mediaStatus() == QMediaPlayer.EndOfMedia:
                self.player.setPosition(0)
            self.player.play()

    def original(self, t=None):
        if not self.preview_range:
            return
        where = self.timeline.pos if t is None else t
        self.preview_range = None
        self.mode.setText("Исходник")
        self.mode_toggle.hide()
        self.all_btn.show()
        if self.video_source:
            self.set_source(self.video_source, where, False)
        else:
            self.player.stop()
            self.current_file = None
            self.screen.status = "Подготовка видео…"
            self.screen.update()
        self.timeline.set_pos(where)
        self.now.setText(clock(where))

    def seek(self, t):
        if not self.media:
            return
        t = min(self.media.duration, max(0, t))
        if self.preview_range and not self.preview_range[0] <= t < self.preview_range[1]:
            self.original(t)
        self.player.pause()
        self.timeline.set_pos(t, self.timeline.drag != "seek")
        self.now.setText(clock(t))
        if self.resume_at is not None:
            self.resume_at = (t - (self.preview_range[0] if self.preview_range else 0), False)
        if self.current_file:
            self.refresh_timer.start(24 if self.timeline.drag == "seek" else 1)

    def scrub(self):
        off = self.preview_range[0] if self.preview_range else 0
        self.player.setPosition(max(0, math.ceil((self.timeline.pos - off) * 1000 - 1e-6)))

    def step(self, delta):
        fps = self.timeline.fps
        self.seek((round(self.timeline.pos * fps) + delta) / fps)

    def escape(self):
        if "main" in self.jobs:
            self.stop_render()
        elif self.preview_range:
            self.original()
        elif self.media:
            self.timeline.cursor_in = None
            self.select(-1)
            self.hint()

    def preview(self, all_spans=False):
        if not all_spans and (self.selected < 0 or not self.current().enabled):
            self.notify("Сначала выдели активный участок")
            return
        clips = [c.copy() for c in self.regions if c.enabled] if all_spans else [self.current().copy()]
        if not clips:
            return
        key = (clips, self.settings, all_spans)
        if self.preview_cache and self.preview_cache[0] == key:
            if self.preview_range:
                self.player.setPosition(0)
                self.player.play()
            else:
                self.show_preview(self.preview_cache[1], all_spans)
            return
        self.original()
        self.busy(True)
        path = self.folder / (uuid.uuid4().hex + ".mp4")
        start = 0 if all_spans else max(0, clips[0].start - 0.65)
        end = self.media.duration if all_spans else min(self.media.duration, clips[0].end + 0.65)
        media, settings = self.media, self.settings

        def ready(result):
            old = self.preview_cache
            self.preview_cache = key, result
            if old:
                with contextlib.suppress(OSError):
                    old[1][0].unlink()
            self.show_preview(result, all_spans)

        self.task(
            "main", lambda job, send: render(job, media, settings, clips, path, True, start, end), ready
        )

    def show_preview(self, result, all_spans):
        path, begin, length = result
        self.preview_range = (begin, begin + length)
        self.mode.setText("Все эффекты" if all_spans else "Петля   /   " + NAMES[self.current().style])
        self.mode_toggle.show()
        self.all_btn.hide()
        self.set_source(path, 0, True)
        self.notify("Предпросмотр со звуком    ·    Esc — к исходнику")

    def export(self, options=False):
        if not options and not any(c.enabled for c in self.regions):
            self.notify("Добавь хотя бы один активный участок")
            return
        self.player.pause()
        dialog = ExportDialog(self, self.settings, self.media, options)
        if dialog.exec() != QDialog.Accepted:
            return
        if self.settings != dialog.settings():
            self.original()
            self.remember()
            self.settings = dialog.settings()
            self.changed()
        if options:
            self.notify("Параметры применены к предпросмотру и экспорту")
            return
        path = self.media.path
        dest, _ = QFileDialog.getSaveFileName(
            self, "Куда сохранить видео", str(path.with_name(path.stem + "_mosh.mp4")), "Видео MP4 (*.mp4)"
        )
        if dest:
            self.export_to(Path(dest))

    def export_to(self, path):
        if path.suffix.lower() != ".mp4":
            self.error("Выбери расширение .mp4")
            return
        self.busy(True)
        media, settings, regions = self.media, self.settings, [c.copy() for c in self.regions]
        self.task("main", lambda job, send: render(job, media, settings, regions, path), self.exported)

    def exported(self, result):
        self.last_result = result[0]
        self.notice.setText("Готово   ·   " + self.last_result.name)
        self.notice.setToolTip(str(self.last_result))
        self.open_file.show()
        self.open_dir.show()

    def reveal(self, directory):
        if self.last_result:
            path = self.last_result.parent if directory else self.last_result
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, "timeline"):
            self.timeline.setFixedHeight(max(146, min(186, self.height() // 3 - 118)))
            self.info.setVisible(self.width() >= 1080)

    def dragEnterEvent(self, event):
        urls = event.mimeData().urls()
        if "main" not in self.jobs and urls and urls[0].isLocalFile():
            self.landing.hover = True
            self.landing.update()
            event.acceptProposedAction()

    def dragLeaveEvent(self, event):
        self.landing.hover = False
        self.landing.update()

    def dropEvent(self, event):
        self.dragLeaveEvent(event)
        urls = event.mimeData().urls()
        if urls and "main" not in self.jobs:
            event.acceptProposedAction()
            self.load(Path(urls[0].toLocalFile()))

    def closeEvent(self, event):
        if not self.closing:
            if (
                "main" in self.jobs
                and QMessageBox.question(
                    self, "Остановить обработку?", "Отменить текущую операцию и выйти?"
                )
                != QMessageBox.Yes
            ):
                event.ignore()
                return
            if not self.confirm():
                event.ignore()
                return
            self.closing = True
            self.player.stop()
            self.player.setSource(QUrl())
            self.refresh_timer.stop()
            for task, _, _ in self.tasks.values():
                task.job.cancel()
        if self.tasks:
            event.ignore()
            self.setEnabled(False)
            return
        shutil.rmtree(self.work, ignore_errors=True)
        event.accept()


def main():
    if sys.platform == "win32":
        import ctypes

        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("nvghuh.nvghMOSH")
    app = QApplication(sys.argv)
    app.setWindowIcon(QIcon(QPixmap.fromImage(logo(256))))
    app.setApplicationName(TITLE)
    app.setStyle("Fusion")
    app.setStyleSheet(STYLE)
    folder = Path(QStandardPaths.writableLocation(QStandardPaths.AppLocalDataLocation))
    folder.mkdir(parents=True, exist_ok=True)
    logger.setLevel(logging.INFO)
    logger.addHandler(
        RotatingFileHandler(folder / "editor.log", maxBytes=200000, backupCount=1, encoding="utf8")
    )

    def exception(kind, value, tb):
        logger.error("Editor", exc_info=(kind, value, tb))
        if sys.stderr:
            traceback.print_exception(kind, value, tb)

    sys.excepthook = exception
    w = Window()
    if sys.argv[1:] == ["--self-test"]:
        from selftest import check

        sys.exit(check(w, app))
    w.show()
    if len(sys.argv) > 1:
        QTimer.singleShot(30, lambda: w.load(Path(sys.argv[1])))
    sys.exit(app.exec())


if __name__ == "__main__":
    main()

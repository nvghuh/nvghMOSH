from engine import geometry, rate_for
from model import ASPECT, COLORS, LIMITS, NAMES, QUALITY, RATES, SIZES, Output, clock
from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QComboBox, QDialog, QFrame, QGridLayout, QScrollArea, QSpinBox, QWidget
from widgets import CENTER, LIME, MUTED, Number, Position, Slider, box, btn, frame, icon, label

DIGITAL = [
    (
        "repeat",
        "Повтор движения",
        "мс",
        "Сколько времени повторять движение одного P-кадра. Не дольше одного цикла.",
    ),
    ("interval", "Цикл", "мс", "Период срыва изображения и заикания."),
    (
        "recover",
        "Восстановление",
        "мс",
        "Через сколько вернуть целый кадр. 0 — без восстановления до конца участка.",
    ),
    ("scale", "Размер блоков", "×", "Увеличение блоков кодека. 1 сохраняет больше деталей."),
    ("blocks", "Залипание блоков", "%", "Доля макроблоков из прошлого цикла."),
    ("trail", "След движения", "%", "Как долго сохраняется предыдущее изображение."),
    ("shift", "Сдвиг цвета", "%", "Горизонтальное расхождение цветовых каналов."),
]
TAPE = [
    ("tracking", "Срыв трекинга"),
    ("jitter", "Дрожание строк"),
    ("bleed", "Смещение цвета"),
    ("noise", "Шум ленты"),
    ("soft", "Потеря резкости"),
    ("skew", "Загиб сверху"),
    ("head", "Шум снизу"),
    ("dropout", "Выпадение строк"),
    ("weave", "Чересстрочность"),
]
AUDIO = [
    ("stutter", "Заикание"),
    ("grain", "Длина петли", "мс", "Длительность повторяемого звука, максимум половина цикла."),
    ("crush", "Снижение битности"),
    ("reverse", "Обратный ход"),
    ("echo", "Эхо"),
    ("gate", "Провалы"),
]
TAPESOUND = [("wow", "Детонация"), ("hiss", "Шипение"), ("muffle", "Потеря высоких")]


class Param(QWidget):
    changed = Signal(str, int)

    def __init__(self, key, name, unit="%", helptext=""):
        super().__init__()
        self.key = key
        layout = box(self, space=7)
        self.title = label(name, 12, "#c7c9d2")
        self.title.setMinimumWidth(128)
        layout.addWidget(self.title)
        self.slide = Slider(Qt.Horizontal)
        self.slide.setMinimumWidth(45)
        self.slide.setRange(*LIMITS.get(key, (0, 100)))
        layout.addWidget(self.slide, 1)
        self.num = Number()
        self.num.setRange(self.slide.minimum(), self.slide.maximum())
        self.num.setButtonSymbols(QSpinBox.NoButtons)
        self.num.setFixedSize(69, 26)
        self.num.setAlignment(CENTER)
        self.num.setKeyboardTracking(False)
        self.num.setSuffix(" " + unit)
        self.num.setStyleSheet("font-family:Consolas;font-size:12px;padding:1px;")
        layout.addWidget(self.num)
        self.slide.valueChanged.connect(self.num.setValue)
        self.num.valueChanged.connect(self.slide.setValue)
        self.num.valueChanged.connect(lambda value: self.changed.emit(key, value))
        self.setToolTip(helptext or name)

    def sync(self, c):
        self.blockSignals(True)
        self.num.setValue(getattr(c, self.key))
        self.blockSignals(False)


class Inspector(QFrame):
    style_changed = Signal(int)
    param = Signal(str, int)
    times = Signal(bool, float)
    preview = Signal()
    donor = Signal(bool)
    toggle = Signal()

    def __init__(self):
        super().__init__()
        self.setObjectName("pane")
        self.setMinimumWidth(345)
        self.setMaximumWidth(375)
        wrap = box(self, True, 13, 9)
        top = box()
        self.heading = label("Настройки", 16, "#f3f5f8", 650)
        top.addWidget(self.heading)
        top.addStretch()
        self.enabled_btn = btn("", "eye", "Включить или временно выключить эффект", "flat", 28)
        self.reset = btn("", "reset", "Вернуть настройки пресета", "flat", 28)
        self.enabled_btn.clicked.connect(self.toggle)
        self.reset.clicked.connect(lambda: self.style_changed.emit(self.current))
        top.addWidget(self.enabled_btn)
        top.addWidget(self.reset)
        wrap.addLayout(top)
        timebox = box(space=5)
        self.start, self.end = Position(), Position()
        for w, name in [(self.start, "От"), (self.end, "До")]:
            timebox.addWidget(label(name, 12, MUTED))
            timebox.addWidget(w, 1)
        self.start.editingFinished.connect(lambda: self.times.emit(True, self.start.value()))
        self.end.editingFinished.connect(lambda: self.times.emit(False, self.end.value()))
        wrap.addLayout(timebox)
        self.current = 0
        self.styles = []
        grid = QGridLayout()
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setSpacing(5)
        for i, name in enumerate(NAMES):
            b = btn(name, str(i), height=30)
            b.setIcon(icon(str(i), COLORS[i]))
            b.setStyleSheet(
                "QPushButton{font-size:12px;padding:3px 1px;border-radius:6px; background:#24252c;}"
                + "QPushButton:hover{background:#363842;}QPushButton:checked{color:"
                + COLORS[i]
                + ";border:1px solid "
                + COLORS[i]
                + ";background:#2c3031;}"
            )
            b.setCheckable(True)
            b.clicked.connect(lambda checked=False, k=i: self.choose(k))
            self.styles.append(b)
            grid.addWidget(b, i // 3, i % 3)
        wrap.addLayout(grid)
        tabs = frame("sub")
        bar = box(tabs, margin=3, space=2)
        self.video = btn("Видео", "film", style="tab", height=27)
        self.audio = btn("Звук", "wave", style="tab", height=27)
        for b in [self.video, self.audio]:
            b.setCheckable(True)
            bar.addWidget(b, 1)
        self.video.clicked.connect(lambda: self.tab(False))
        self.audio.clicked.connect(lambda: self.tab(True))
        wrap.addWidget(tabs)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        form = QWidget()
        form.setObjectName("parameters")
        form.setStyleSheet("#parameters {background:#1b1c21;}")
        inside = box(form, True, 0, 5)
        self.reference = QWidget()
        ref = box(self.reference, space=4)
        self.pick = btn(
            "Взять текущий кадр",
            "film",
            "Поставь курсор на нужный кадр исходника. Движение участка будет применено к нему.",
            height=29,
        )
        self.clear = btn("", "close", "Вернуть предыдущий кадр в качестве основы", "flat", 28)
        self.pick.clicked.connect(lambda: self.donor.emit(True))
        self.clear.clicked.connect(lambda: self.donor.emit(False))
        ref.addWidget(self.pick, 1)
        ref.addWidget(self.clear)
        inside.addWidget(self.reference)
        self.controls = {}
        self.groups = {}
        for name, rows in [
            (
                "v",
                [
                    ("amount", "Сила эффекта"),
                    (
                        "fade",
                        "Вход и выход",
                        "мс",
                        "Время плавного перехода изображения и звука с каждой стороны.",
                    ),
                ],
            ),
            ("d", DIGITAL),
            ("t", TAPE),
            ("a", [("sound", "Сила эффекта", "%", "0 — исходный звук.")]),
            ("ad", AUDIO),
            ("at", TAPESOUND),
        ]:
            self.groups[name] = []
            for row in rows:
                control = Param(*row)
                control.changed.connect(self.param)
                inside.addWidget(control)
                self.controls[row[0]] = control
                self.groups[name].append(control)
        inside.addStretch()
        self.scroll.setWidget(form)
        wrap.addWidget(self.scroll, 1)
        self.preview_btn = btn(
            "  Просмотр участка",
            "play",
            "Собрать и зациклить выделение с небольшими полями   ·   P",
            "ghost",
            38,
        )
        self.preview_btn.clicked.connect(self.preview)
        wrap.addWidget(self.preview_btn)
        self.tab(False)

    def choose(self, i):
        if i != self.current:
            self.style_changed.emit(i)
        else:
            self.styles[i].setChecked(True)

    def tab(self, audio):
        self.video.setChecked(not audio)
        self.audio.setChecked(audio)
        groups = (
            ("a", "ad" if self.current < 4 else "at") if audio else ("v", "d" if self.current < 4 else "t")
        )
        self.reference.setVisible(not audio and self.current < 4)
        for name, rows in self.groups.items():
            for control in rows:
                control.setVisible(name in groups)
        self.scroll.verticalScrollBar().setValue(0)

    def times_sync(self, c, media):
        for widget, value in ((self.start, c.start), (self.end, c.end)):
            widget.blockSignals(True)
            widget.setRange(0, media.duration)
            widget.setSingleStep(1 / float(media.fps))
            widget.setValue(value)
            widget.blockSignals(False)

    def sync(self, i, c, media):
        selected = i >= 0
        self.heading.setText(f"Участок {i + 1:02}" if selected else "Новый участок")
        self.enabled_btn.setVisible(selected)
        self.enabled_btn.setIcon(icon("eye" if c.enabled else "off"))
        self.start.setEnabled(selected)
        self.end.setEnabled(selected)
        self.times_sync(c, media)
        self.audio.setEnabled(media.audio)
        self.audio.setToolTip("" if media.audio else "В исходном файле нет звука")
        self.preview_btn.setEnabled(selected and c.enabled)
        self.current = c.style
        self.pick.setEnabled(selected)
        self.clear.setVisible(c.donor >= 0)
        self.pick.setText("Опора   " + clock(c.donor) if c.donor >= 0 else "Опора из текущего кадра")
        self.reference.setEnabled(selected)
        for k, b in enumerate(self.styles):
            b.setChecked(k == c.style)
        for control in self.controls.values():
            control.sync(c)
        self.tab(media.audio and self.audio.isChecked())


class ExportDialog(QDialog):
    def __init__(self, parent, settings, media, options=False):
        super().__init__(parent)
        self.setWindowTitle("Формат проекта" if options else "Экспорт MP4")
        self.setMinimumWidth(426)
        self.media = media
        wrap = box(self, True, 22, 12)
        wrap.addWidget(label("Формат проекта" if options else "Экспорт видео", 21, "#f7f7f9", 650))
        self.fields = {}
        for key, title, names in [
            ("aspect", "Кадр", ASPECT),
            ("size", "Размер", SIZES),
            ("fps", "Кадров в секунду", RATES),
            ("quality", "Качество", QUALITY),
            ("encoder", "Кодирование", ("Процессор  ·  H.264", "AMD AMF  ·  H.264")),
        ]:
            row = box()
            row.addWidget(label(title, 13, "#c3c6d0"), 2)
            combo = QComboBox()
            combo.addItems(names)
            combo.setCurrentIndex(getattr(settings, key))
            self.fields[key] = combo
            row.addWidget(combo, 3)
            wrap.addLayout(row)
        gain = box()
        gain.addWidget(label("Громкость звука", 13, "#c3c6d0"), 2)
        self.volume = QSpinBox()
        self.volume.setRange(-24, 18)
        self.volume.setSuffix(" дБ")
        self.volume.setValue(settings.volume)
        self.volume.setEnabled(media.audio)
        gain.addWidget(self.volume, 3)
        wrap.addLayout(gain)
        self.info = label("", 13, LIME, 500, True)
        wrap.addWidget(self.info)
        wrap.addWidget(
            label(
                "MP4   /   H.264   /   SDR" + ("   /   AAC 48 кГц" if media.audio else "   /   без звука"),
                12,
                MUTED,
            )
        )
        for combo in self.fields.values():
            combo.currentIndexChanged.connect(self.update_info)
        self.update_info()
        row = box()
        cancel = btn("Отмена", height=38)
        commit = btn(
            "  Применить" if options else "  Выбрать файл…",
            "check" if options else "export",
            style="primary",
            height=38,
        )
        cancel.clicked.connect(self.reject)
        commit.clicked.connect(self.accept)
        commit.setDefault(True)
        row.addStretch()
        row.addWidget(cancel)
        row.addWidget(commit)
        wrap.addLayout(row)

    def settings(self):
        return Output(volume=self.volume.value(), **{k: v.currentIndex() for k, v in self.fields.items()})

    def update_info(self):
        s = self.settings()
        w, h = geometry(self.media, s)
        self.info.setText(f"{w} × {h}   /   {float(rate_for(self.media, s)):.3f} fps")

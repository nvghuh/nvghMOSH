# Сторонние компоненты

В сборку nvghMOSH для Windows входят следующие компоненты. Лицензии в этой папке относятся к соответствующим сторонним библиотекам и программам.

| Компонент | Источники и уведомления |
|---|---|
| CPython 3.12 | [Исходники](https://github.com/python/cpython/tree/3.12) · [Лицензия](Python.txt) |
| NumPy 2.4.6 | [Исходники](https://github.com/numpy/numpy/tree/v2.4.6) · [Лицензии](NumPy.txt) |
| PyAV 19.2.0 | [Исходники](https://github.com/PyAV-Org/PyAV/tree/v19.2.0) · [Лицензия](PyAV.txt) · [Сборки FFmpeg для PyAV](https://github.com/PyAV-Org/pyav-ffmpeg) |
| PySide6, Shiboken и Qt 6.10.3 | © The Qt Company Ltd. и участники проекта. [PySide](https://code.qt.io/cgit/pyside/pyside-setup.git/) · [Qt](https://download.qt.io/archive/qt/6.10/6.10.3/) · [LGPL v3](LGPL-3.0.txt) · [GPL v3](GPL-3.0.txt) |
| FFmpeg | © 2000–2026 FFmpeg developers. [Исходники](https://ffmpeg.org/releases/) · [Сборки для Windows](https://www.gyan.dev/ffmpeg/builds/) · [GPL v3](GPL-3.0.txt) · [LGPL v3](LGPL-3.0.txt) |
| PyInstaller | [Исходники и исключение для загрузчика](https://github.com/pyinstaller/pyinstaller/blob/develop/COPYING.txt) |

Приложение использует библиотеки, поставляемые с PyAV и Qt Multimedia, а также запускает отдельный процесс FFmpeg 9.0.2. Бинарный файл FFmpeg поставляется без изменений из [imageio-ffmpeg 0.8.2](https://pypi.org/project/imageio-ffmpeg/0.8.2/). Его конфигурацию можно посмотреть командой `ffmpeg.exe -buildconf`.

Для запуска с другими совместимыми версиями библиотек используйте исходники в [studio](../../studio), установите выбранные зависимости вместо закреплённых в requirements.txt и запустите `studio/app.py`. Для повторной упаковки используйте [build.ps1](../../studio/build.ps1).

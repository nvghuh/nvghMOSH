$ErrorActionPreference='Stop'
Set-Location $PSScriptRoot/..
$python='.dev/studioenv/Scripts/python.exe'
if (!(Test-Path $python)) {
    uv venv --python 3.12 .dev/studioenv
    uv pip install --python $python -r studio/requirements.txt
}
if (!(Test-Path .dev/ffmpeg.exe)) {throw 'Expected .dev/ffmpeg.exe with zscale and libx264'}
& $python -m PyInstaller --noconfirm --windowed --onefile --noupx --name nvghMOSH --icon "$PWD/studio/icon.ico" --workpath .dev/build --specpath .dev --distpath . --add-data "$PWD/studio/icon.png;." --add-binary "ffmpeg.exe;." --collect-submodules av --exclude-module tkinter --exclude-module PySide6.QtQuick --exclude-module PySide6.QtQml --exclude-module PySide6.QtWebEngineCore --log-level WARN studio/app.py
if ($LASTEXITCODE -ne 0) {throw 'Build failed'}
Get-Item nvghMOSH.exe | Select-Object Name,Length
$test=Start-Process -FilePath "$PWD/nvghMOSH.exe" -ArgumentList '--self-test' -PassThru -WindowStyle Hidden
if(!$test.WaitForExit(90000)) {throw 'Self-test timeout'}
Get-Content "$env:TEMP/nvghMOSH-test.txt"
if($test.ExitCode -ne 0) {throw "Executable test failed ($($test.ExitCode))"}



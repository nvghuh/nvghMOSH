# Download the pinned Windows FFmpeg binary and verify both archive and executable.
$ErrorActionPreference = 'Stop'
$dir = Join-Path $PSScriptRoot '../.dev'
New-Item $dir -ItemType Directory -Force | Out-Null
$out = Join-Path $dir 'ffmpeg.exe'
if (Test-Path -LiteralPath $out) { throw 'ffmpeg.exe already exists in .dev' }
$url = 'https://files.pythonhosted.org/packages/d9/07/73b19acba7237928a8199c5526d9370b842bf51db457c4cbe835d7d2b9cd/imageio_ffmpeg-0.8.2-py3-none-win_amd64.whl'
$archive = [IO.Path]::GetTempFileName()
$binary = [IO.Path]::GetTempFileName()
try {
    Invoke-WebRequest $url -OutFile $archive
    if ((Get-FileHash $archive).Hash -ne 'C5D528E1DAA9C17C71D7A600C31E1A0983CA739A20DD014159B2B7431B0B1EA7') {
        throw 'Unexpected FFmpeg archive hash'
    }
    $zip = [IO.Compression.ZipFile]::OpenRead($archive)
    try {
        $entry = $zip.GetEntry('imageio_ffmpeg/binaries/ffmpeg-win-x86_64-v9.0.2.exe')
        [IO.Compression.ZipFileExtensions]::ExtractToFile($entry,$binary,$true)
    } finally { $zip.Dispose() }
    if ((Get-FileHash $binary).Hash -ne '3256173F3F8BFFD7DF12227C68ADF68025EDB1832273A9530688A7BB1ED8EDEC') {
        throw 'Unexpected FFmpeg executable hash'
    }
    [IO.File]::Copy($binary, $out, $false)
} finally {
    Remove-Item -LiteralPath $archive,$binary -ErrorAction SilentlyContinue
}

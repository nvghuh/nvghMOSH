# Convert the application artwork into the multi-resolution Windows icon.
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName PresentationCore
$source = [Windows.Media.Imaging.BitmapFrame]::Create([uri]"$PSScriptRoot/icon.png")
if ($source.PixelWidth -ne $source.PixelHeight) { throw 'Expected a square icon' }
$sizes = 16,20,24,32,40,48,64,96,128,256
$buffer = [IO.MemoryStream]::new()
$writer = [IO.BinaryWriter]::new($buffer)
$writer.Write([uint16]0)
$writer.Write([uint16]1)
$writer.Write([uint16]$sizes.Count)
$offset = 6 + 16 * $sizes.Count
foreach ($size in $sizes) {
    $scale = $size / $source.PixelWidth
    $transform = [Windows.Media.ScaleTransform]::new($scale,$scale)
    $image = [Windows.Media.Imaging.TransformedBitmap]::new($source,$transform)
    if ($image.PixelWidth -ne $size) { throw 'Unexpected frame size' }
    $encoder = [Windows.Media.Imaging.PngBitmapEncoder]::new()
    $encoder.Frames.Add([Windows.Media.Imaging.BitmapFrame]::Create($image))
    $data = [IO.MemoryStream]::new()
    $encoder.Save($data)
    $writer.Write([byte]($size % 256))
    $writer.Write([byte]($size % 256))
    $writer.Write([uint16]0)
    $writer.Write([uint16]1)
    $writer.Write([uint16]32)
    $writer.Write([uint32]$data.Length)
    $writer.Write([uint32]$offset)
    $pos = $buffer.Position
    $buffer.Position = $offset
    $writer.Write($data.ToArray())
    $offset = $buffer.Position
    $buffer.Position = $pos
    $data.Dispose()
}
[IO.File]::WriteAllBytes("$PSScriptRoot/icon.ico",$buffer.ToArray())
$writer.Dispose()

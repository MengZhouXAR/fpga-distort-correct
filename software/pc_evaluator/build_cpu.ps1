$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot
$dpiManifest = Join-Path $PSScriptRoot 'windows_app.manifest'
$OutputRoot = if ($env:FPGA_BUILD_OUTPUT) { $env:FPGA_BUILD_OUTPUT } else { 'release' }
$builder = if ($env:FPGA_BUILD_PYTHON) { $env:FPGA_BUILD_PYTHON } else { Join-Path $PSScriptRoot '..\..\gpu_runtime\Scripts\python.exe' }
if (!(Test-Path -LiteralPath $builder)) { throw 'Set FPGA_BUILD_PYTHON to a Python with PyInstaller installed.' }
$assets = Join-Path $PSScriptRoot 'package_assets\examples'
New-Item -ItemType Directory -Force -Path $assets | Out-Null
if (!(Test-Path -LiteralPath (Join-Path $assets 'corrected.jpg'))) {
    Copy-Item -LiteralPath '..\ph\效果\矫正过后\WIN_20260913_15_36_42_Pro.jpg' -Destination (Join-Path $assets 'corrected.jpg')
}
if (!(Test-Path -LiteralPath (Join-Path $assets 'original.jpg'))) {
    Copy-Item -LiteralPath '..\ph\效果\原图\WIN_20260913_15_42_51_Pro.jpg' -Destination (Join-Path $assets 'original.jpg')
}
& $builder -m PyInstaller --clean --noconfirm --manifest "$dpiManifest" --onedir --windowed --name FPGA_Evaluator_CPU --distpath $OutputRoot --workpath build_cpu --specpath build_cpu --exclude-module cupy --exclude-module cupyx --exclude-module torch --exclude-module scipy --exclude-module matplotlib --copy-metadata numpy --copy-metadata opencv-python --copy-metadata Pillow --copy-metadata pyserial --hidden-import serial.urlhandler.protocol_loop --add-data "${assets}:examples" cpu_main.py
if ($LASTEXITCODE -ne 0) { throw 'CPU build failed' }
$outputPath = if ([System.IO.Path]::IsPathRooted($OutputRoot)) { $OutputRoot } else { Join-Path $PSScriptRoot $OutputRoot }
$package = Join-Path $outputPath 'FPGA_Evaluator_CPU'
Copy-Item -LiteralPath '机械臂试用说明.txt' -Destination $package
Copy-Item -LiteralPath 'CPU使用说明.txt' -Destination $package
Copy-Item -LiteralPath '双窗口使用说明.txt' -Destination $package
Copy-Item -LiteralPath 'FPGA串口控制说明.md' -Destination $package
Copy-Item -LiteralPath 'SFR使用说明.txt','setup_sfr.cmd','setup_sfr.ps1','MTF_MAPPER_LICENSE.txt' -Destination $package
$sfrDownload = Join-Path $package 'tools\downloads'
New-Item -ItemType Directory -Force -Path $sfrDownload | Out-Null
Copy-Item -LiteralPath 'tools\downloads\mtfmapper-0.7.40-win64.exe' -Destination $sfrDownload
Copy-Item -LiteralPath '预览示例.cmd' -Destination $package
$basePython = & $builder -c 'import sys; print(sys.base_prefix)'
$notices = Join-Path $package 'licenses'
New-Item -ItemType Directory -Force -Path $notices | Out-Null
Copy-Item -LiteralPath (Join-Path $basePython 'LICENSE.txt') -Destination (Join-Path $notices 'Python-LICENSE.txt')
$tclLicense = Join-Path $basePython 'tcl\tcl8.6\license.terms'
if (Test-Path -LiteralPath $tclLicense) { Copy-Item -LiteralPath $tclLicense -Destination (Join-Path $notices 'Tcl-license.terms') }
Compress-Archive -LiteralPath $package -DestinationPath (Join-Path $outputPath 'FPGA_Evaluator_CPU_Windows_x64.zip') -Force

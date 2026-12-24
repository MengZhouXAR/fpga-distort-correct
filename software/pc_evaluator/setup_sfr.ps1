$ErrorActionPreference = 'Stop'
$installer = Join-Path $PSScriptRoot 'tools\downloads\mtfmapper-0.7.40-win64.exe'
$destination = Join-Path $PSScriptRoot 'tools\mtf_mapper'
if (!(Test-Path -LiteralPath $installer)) { throw 'Official MTF Mapper installer is missing.' }
$process = Start-Process -FilePath $installer -ArgumentList @('/S', ('/D=' + $destination)) -WindowStyle Hidden -PassThru -Wait
if ($process.ExitCode -ne 0) { throw ('MTF Mapper setup failed: ' + $process.ExitCode) }
if (!(Test-Path -LiteralPath (Join-Path $destination 'bin\mtf_mapper.exe'))) { throw 'MTF Mapper executable was not installed.' }
Write-Host 'MTF Mapper installed. Open the evaluator and click MTF / SFR.'

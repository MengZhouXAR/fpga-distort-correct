$ErrorActionPreference='Stop'
Set-Location (Split-Path $PSScriptRoot -Parent)
$ms=$env:MODELSIM_BIN
if (-not $env:MODELSIM_BIN) {throw 'Set MODELSIM_BIN to the directory containing vlog.exe and vsim.exe.'}
$lib='verification/exposure_dark_work'
if(!(Test-Path "$lib/_info")){& "$ms/vlib.exe" $lib}
& "$ms/vlog.exe" -work $lib source/rtl/adaptive/lowlight_denoise.v source/rtl/adaptive/adaptive_gamma_lut.v source/rtl/adaptive/adaptive_gamma.v -sv verification/tb_dark_preservation.sv -l verification/exposure_dark_compile.log
if($LASTEXITCODE){throw 'Dark preservation RTL compile failed'}
& "$ms/vsim.exe" -c -lib $lib tb_dark_preservation -do 'run -all; quit -code 0' -l verification/exposure_dark.log
$s=Get-Content verification/exposure_dark.log -Raw
if($LASTEXITCODE -or $s -match '\*\* (Fatal|Error|Warning)|(Errors|Warnings): [1-9]' -or $s -notmatch 'PASS dark preservation'){throw 'Dark preservation regression failed'}
Write-Output 'PASS integrated dark preservation'

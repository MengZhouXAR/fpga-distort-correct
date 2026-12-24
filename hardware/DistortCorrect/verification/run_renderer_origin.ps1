$ErrorActionPreference='Stop'
Set-Location (Split-Path $PSScriptRoot -Parent)
$ms=$env:MODELSIM_BIN
if (-not $env:MODELSIM_BIN) {throw 'Set MODELSIM_BIN to the directory containing vlog.exe and vsim.exe.'}
$lib='verification/renderer_origin_work'
if(!(Test-Path "$lib/_info")){& "$ms/vlib.exe" $lib}
& "$ms/vlog.exe" -work $lib source/rtl/fused/rgb565_bilinear_q4.v source/rtl/fused/sparse_map_grid32_rom.v source/rtl/fused/fused_coordinate_mapper.v source/rtl/fused/fused_tile_sampler.v source/rtl/fused/fused_frame_renderer.v -sv verification/tb_renderer_origin.sv -l verification/renderer_origin_compile.log
if($LASTEXITCODE){throw 'Renderer origin compile failed'}
& "$ms/vsim.exe" -c -lib $lib tb_renderer_origin -do 'run -all; quit -code 0' -l verification/renderer_origin.log
$log=Get-Content verification/renderer_origin.log -Raw
if($LASTEXITCODE -or $log -match '\*\* (Fatal|Error|Warning)|(Errors|Warnings): [1-9]' -or $log -notmatch 'PASS renderer origin equivalence'){throw 'Renderer origin equivalence failed'}

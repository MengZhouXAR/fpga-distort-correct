$ErrorActionPreference='Stop'
Set-Location (Split-Path $PSScriptRoot -Parent)
$fpsMs=$env:MODELSIM_BIN
if (-not $env:MODELSIM_BIN) {throw 'Set MODELSIM_BIN to the directory containing vlog.exe and vsim.exe.'}
$fpsLib='verification/interleave_work'
if(!(Test-Path "$fpsLib/_info")){& "$fpsMs/vlib.exe" $fpsLib}
$fpsPds=Get-Content HDMI_IN_DDR3_HDMI_OUT.pds -Raw
$fpsRtl=@([regex]::Matches($fpsPds,'\(_file "(source/[^"\r\n]+\.v)"') | ForEach-Object {$_.Groups[1].Value})
& "$fpsMs/vlog.exe" -work $fpsLib '+incdir+source/rtl' @fpsRtl -sv verification/tb_fps_pipeline.sv verification/delivery/tb_fused_modes_pipeline.sv verification/delivery/tb_modes_control.sv -l verification/interleave_compile.log
if($LASTEXITCODE){throw 'Compile failed'}
function Invoke-FpsSim($name,$top,$extra,$pass){
 & "$fpsMs/vsim.exe" -c -lib $fpsLib $top @extra -do 'run -all; quit -code 0' -l "verification/$name.log"
 $fpsText=Get-Content "verification/$name.log" -Raw
 if($LASTEXITCODE -or $fpsText -match '\*\* (Fatal|Error|Warning)' -or $fpsText -match '(Errors|Warnings): [1-9]' -or $fpsText -notmatch $pass){throw "Failed: $name"}
}
$fpsPass='PASS FPS capture/render/display scoreboard'
Invoke-FpsSim 'interleave_smoke' 'tb_fps_pipeline' @('-gW=256','-gH=128','-gFRAMES=11','-gSAME_EDGE_WRITE=1') $fpsPass
Invoke-FpsSim 'interleave_reset' 'tb_fps_pipeline' @('-gW=256','-gH=128','-gFRAMES=7','-gFAULTS=1','-gFIXED_ANGLE=1','-gREAD_EXTRA_CYCLES=50','-gWRITE_EXTRA_CYCLES=12') $fpsPass
foreach($fpsSign in @(1,-1)){
 $fpsName=if($fpsSign -eq 1){'interleave_yaw30'}else{'interleave_yawm30'}
 Invoke-FpsSim $fpsName 'tb_fps_pipeline' @('-gW=256','-gH=128','-gFRAMES=7','-gPERSPECTIVE=1','-gFIXED_ANGLE=1','-gTEST_C=28378',"-gTEST_S=$($fpsSign*16384)",'-gREAD_EXTRA_CYCLES=50','-gWRITE_EXTRA_CYCLES=12') $fpsPass
}
Invoke-FpsSim 'interleave_circle' 'tb_fps_pipeline' @('-gW=128','-gH=64','-gFRAMES=361','-gFULL_CIRCLE=1','-gREAD_EXTRA_CYCLES=30','-gWRITE_EXTRA_CYCLES=12') $fpsPass
foreach($fpsMode in @(2,3,4)){
 Invoke-FpsSim "interleave_mode_$fpsMode" 'tb_fused_modes_pipeline' @("-gIMAGE_MODE=$fpsMode",'-gDISTORTION=1','-gFRAMES=11','-gREAD_EXTRA_CYCLES=30','-gWRITE_EXTRA_CYCLES=12') 'PASS full brightness'
}
Invoke-FpsSim 'interleave_tb_modes_control' 'tb_modes_control' @() 'PASS protocol'
Invoke-FpsSim 'interleave_tb_modes_frames' 'tb_modes_frames' @() 'PASS multi-frame'
$fpsFull=@('-gW=1920','-gH=1080','-gFRAMES=12','-gDISTORTION=1','-gRATE_TEST=1','-gREAD_EXTRA_CYCLES=30','-gWRITE_EXTRA_CYCLES=12')
Invoke-FpsSim 'interleave_normal' 'tb_fps_pipeline' ($fpsFull+@('-gTEST_C=32767','-gTEST_S=0','-gTARGET_FPS=60')) $fpsPass
Invoke-FpsSim 'interleave_rotate45' 'tb_fps_pipeline' ($fpsFull+@('-gTEST_C=23170','-gTEST_S=23170','-gTARGET_FPS=50')) $fpsPass
Invoke-FpsSim 'interleave_rotate14' 'tb_fps_pipeline' ($fpsFull+@('-gTEST_C=31795','-gTEST_S=7927','-gTARGET_FPS=50')) $fpsPass
Invoke-FpsSim 'interleave_rotate60' 'tb_fps_pipeline' ($fpsFull+@('-gTEST_C=16384','-gTEST_S=28378','-gTARGET_FPS=50')) $fpsPass
Invoke-FpsSim 'interleave_rotate40' 'tb_fps_pipeline' ($fpsFull+@('-gTEST_C=25102','-gTEST_S=21063','-gTARGET_FPS=50')) $fpsPass
Invoke-FpsSim 'interleave_rotate50' 'tb_fps_pipeline' ($fpsFull+@('-gTEST_C=21063','-gTEST_S=25102','-gTARGET_FPS=50')) $fpsPass
Write-Output 'PASS FPS regression'

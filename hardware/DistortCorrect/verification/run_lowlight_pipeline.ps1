$ErrorActionPreference='Stop'
Set-Location (Split-Path $PSScriptRoot -Parent)
$llMs=$env:MODELSIM_BIN
if (-not $env:MODELSIM_BIN) {throw 'Set MODELSIM_BIN to the directory containing vlog.exe and vsim.exe.'}
$llLib='verification/lowlight_pipeline_work'
if(!(Test-Path "$llLib/_info")){& "$llMs/vlib.exe" $llLib}
$llPds=Get-Content HDMI_IN_DDR3_HDMI_OUT.pds -Raw
$llRtl=@([regex]::Matches($llPds,'\(_file "(source/[^"\r\n]+\.v)"')|ForEach-Object {$_.Groups[1].Value})
& "$llMs/vlog.exe" -work $llLib '+incdir+source/rtl' @llRtl -sv verification/tb_fps_pipeline.sv verification/tb_lowlight_tone.sv -l verification/lowlight_final_compile.log
if($LASTEXITCODE){throw 'RTL compile failed'}
function Invoke-LowlightPipeline($name,$top,$extra,$pass){
 $llLog="verification/$name.log"
 & "$llMs/vsim.exe" -c -lib $llLib $top @extra -do 'run -all; quit -code 0' -l $llLog
 $llText=Get-Content $llLog -Raw
 if($LASTEXITCODE -or $llText -match '\*\* (Error|Warning|Fatal)|(Errors|Warnings): [1-9]' -or $llText -notmatch $pass){throw "Failed $llLog"}
}
$llPass='PASS FPS capture/render/display scoreboard'
Invoke-LowlightPipeline 'lowlight_tone' 'tb_lowlight_tone' @() 'ALL TESTS PASSED'
Invoke-LowlightPipeline 'lowlight_pipeline_smoke' 'tb_fps_pipeline' @('-gW=128','-gH=64','-gFRAMES=11','-gREAD_EXTRA_CYCLES=30','-gWRITE_EXTRA_CYCLES=12') $llPass
Invoke-LowlightPipeline 'lowlight_pipeline_adaptation' 'tb_fps_pipeline' @('-gW=128','-gH=64','-gFRAMES=145','-gFIXED_ANGLE=1','-gREAD_EXTRA_CYCLES=30','-gWRITE_EXTRA_CYCLES=12') $llPass
Invoke-LowlightPipeline 'lowlight_pipeline_recovery' 'tb_fps_pipeline' @('-gW=128','-gH=64','-gFRAMES=7','-gFAULTS=1','-gEXTREME_ANGLES=0','-gREAD_EXTRA_CYCLES=30','-gWRITE_EXTRA_CYCLES=12') $llPass
$llFull=@('-gW=1920','-gH=1080','-gFRAMES=12','-gDISTORTION=1','-gRATE_TEST=1','-gREAD_EXTRA_CYCLES=30','-gWRITE_EXTRA_CYCLES=12')
Invoke-LowlightPipeline 'lowlight_fps_normal' 'tb_fps_pipeline' ($llFull+@('-gTEST_C=32767','-gTEST_S=0','-gTARGET_FPS=60')) $llPass
Invoke-LowlightPipeline 'lowlight_fps_rotate45' 'tb_fps_pipeline' ($llFull+@('-gTEST_C=23170','-gTEST_S=23170','-gTARGET_FPS=50')) $llPass
Write-Output 'PASS LowLight pipeline regression'

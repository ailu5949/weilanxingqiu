$ErrorActionPreference='Stop'
$test=Join-Path $env:TEMP ('WhiteCheck-'+[guid]::NewGuid())
$d="$test\独立工具\白蛇版本库"
New-Item -Type Directory $d -Force|Out-Null
Copy-Item .\白蛇推荐版本切换.exe $d
$vs='2.10.57','2.10.56','2.10.55','2.10.54','2.10.53','2.10.52','2.10.51','2.10.50','2.10.49','2.10.48','2.10.47','2.10.46','2.10.45','2.10.44','2.10.43','2.10.42','2.10.41','2.10.39'
foreach($v in $vs){Copy-Item $v $d -Recurse}
$a="$test\独立工具\白蛇推荐"
$b="$test\dist\授权版\猫头鹰-蔚蓝助手-2.10.44\_internal\white"
foreach($t in $a,$b){
 New-Item -Type Directory "$t\_internal" -Force|Out-Null
 Copy-Item 2.10.44\白蛇推荐.exe $t
 Copy-Item 2.10.44\base_library.zip "$t\_internal"
}
function runCheck($v,$want){
 $p=Start-Process "$d\白蛇推荐版本切换.exe" -ArgumentList "--switch=$v" -PassThru -Wait -WindowStyle Hidden
 if($p.ExitCode -ne $want){throw "switch $v failed $($p.ExitCode)"}
}
foreach($v in ($vs+'2.10.44')){
 runCheck $v 0
 foreach($t in $a,$b){
  foreach($k in '白蛇推荐.exe','_internal\base_library.zip'){
   if((Get-FileHash "$t\$k").Hash -ne (Get-FileHash "$v\$(Split-Path $k -Leaf)").Hash){throw 'mismatch'}
  }
 }
}
Set-Content "$b\_internal\base_library.zip" 'custom'
runCheck '2.10.39' 1
if((Get-FileHash "$a\白蛇推荐.exe").Hash -ne (Get-FileHash "2.10.44\白蛇推荐.exe").Hash){throw 'partial switch'}
"PASS 18 versions + restore + custom file protection"

& "$env:windir/Microsoft.NET/Framework64/v4.0.30319/csc.exe" /nologo /target:winexe /optimize+ /resource:维护\版本表.tsv,versions /out:白蛇推荐版本切换.exe 维护\版本切换.cs
if($LASTEXITCODE){throw "编译失败"}

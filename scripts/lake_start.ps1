# 0번 배치 시작기 — 로컬 벡터DB(Postgres)를 켜고, 배치를 이 창과 상관없이 뒤에서 돌린다.
#
# 왜 이렇게 하나: Claude 세션이나 PowerShell 창이 닫히면 거기서 띄운 프로그램도 같이 꺼진다.
# (실제로 첫날 Postgres가 그렇게 꺼졌다.) WMI로 띄우면 창과 무관한 독립 프로세스가 된다.
#
# 사용:
#   powershell -ExecutionPolicy Bypass -File scripts\lake_start.ps1            # DB만 켜기
#   powershell -ExecutionPolicy Bypass -File scripts\lake_start.ps1 parse      # DB 켜고 파싱 배치
#   powershell -ExecutionPolicy Bypass -File scripts\lake_start.ps1 "run --max-usd 50"   # 파싱+임베딩 계속
# 로그: E:\insure-copilot-data\lake\batch_<날짜시각>.log, DB 로그: E:\insure-copilot-data\lake\pg.log

param([string]$Batch = "")

$pgbin = "E:\insure-copilot-data\_tools\pgsql\bin"
$pgdata = "E:\insure-copilot-data\pgdata"
$lake = "E:\insure-copilot-data\lake"
$repo = "C:\develop\gaon-ax"   # 영문 경로(2026-12-13 폴더 이름 변경)

function Start-Detached([string]$cmd) {
    $r = Invoke-CimMethod -ClassName Win32_Process -MethodName Create -Arguments @{ CommandLine = $cmd; CurrentDirectory = $repo }
    if ($r.ReturnValue -ne 0) { throw "프로세스 시작 실패: $cmd" }
}

& "$pgbin\pg_isready.exe" -q -p 54329
if ($LASTEXITCODE -ne 0) {
    Start-Detached "`"$pgbin\pg_ctl.exe`" -D `"$pgdata`" -l `"$lake\pg.log`" start"
    for ($i = 0; $i -lt 40; $i++) {
        Start-Sleep 3
        & "$pgbin\pg_isready.exe" -q -p 54329
        if ($LASTEXITCODE -eq 0) { break }
    }
}
& "$pgbin\pg_isready.exe" -p 54329

if ($Batch) {
    $log = Join-Path $lake ("batch_" + (Get-Date -Format "yyyyMMdd_HHmmss") + ".log")
    # SSLKEYLOGFILE(Avast)는 lake_batch.py가 시작할 때 지운다
    Start-Detached "cmd /c `"$repo\.venv\Scripts\python.exe scripts\lake_batch.py $Batch > `"$log`" 2>&1`""
    Write-Output "배치 시작: $Batch → $log"
}

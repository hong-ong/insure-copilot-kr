# 0번 무료 한도 운영 — 매일 새벽 1시에 배치를 돌리는 Windows 예약 작업을 등록·해제한다.
#
# 등록은 재홍 허락(2026-12-08)으로 해 두고, 실제 임베딩은 E:\insure-copilot-data\lake\approval.json
# (규칙 승인 기록, scope=full)이 생긴 뒤에만 돈다. 그 전에는 예약 실행이 "실행 거부"만 남기고 끝난다.
# 배치는 하루 몫(데모용 30%·최소 200회 남김)·429·새벽 1~7시 창에 닿으면 스스로 멈추고,
# 끝날 때 E:\insure-copilot-data\lake\daily_log.md 에 진행 기록 한 줄을 남긴다.
#
# 등록: powershell -ExecutionPolicy Bypass -File scripts\lake_schedule.ps1 -Confirmed 2026-12-08 -Rpd 1000 -Rpm 100 -Tpm 30000
# 해제: powershell -ExecutionPolicy Bypass -File scripts\lake_schedule.ps1 -Remove

param(
    [string]$Confirmed = "",
    [int]$Rpd = 0,
    [int]$Rpm = 60,
    [int]$Tpm = 30000,
    [switch]$Remove
)

$name = "GaonLakeEmbedNightly"
if ($Remove) {
    Unregister-ScheduledTask -TaskName $name -Confirm:$false
    exit 0
}
if (-not $Confirmed -or $Rpd -le 0) {
    Write-Output "등록 거부: -Confirmed(결제 미연결 확인 날짜)와 -Rpd(AI Studio 하루 요청 한도)가 필요합니다."
    exit 1
}
$start = "C:\develop\AIPM8~1\scripts\lake_start.ps1"
$batch = "run --free-tier-confirmed $Confirmed --rpd $Rpd --rpm $Rpm --tpm $Tpm --window 01-07"
$action = New-ScheduledTaskAction -Execute "powershell.exe" `
    -Argument "-NoProfile -ExecutionPolicy Bypass -File $start `"$batch`"" `
    -WorkingDirectory "C:\develop\AIPM8~1"
$trigger = New-ScheduledTaskTrigger -Daily -At "01:00"
# 노트북 배터리여도 돌고, 6시간 넘게 붙잡지 않는다 (배치는 07시에 스스로 멈춤)
$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
    -ExecutionTimeLimit (New-TimeSpan -Hours 7)
Register-ScheduledTask -TaskName $name -Action $action -Trigger $trigger -Settings $settings `
    -Description "가온 0번: 교보 약관 무료 한도 임베딩 (규칙 승인 기록이 있어야 실제로 돎)" -Force |
    Select-Object TaskName, State

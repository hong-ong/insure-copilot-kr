# 0번 무료 한도 운영 — 매일 새벽 1시에 배치를 돌리는 Windows 예약 작업을 등록·해제한다.
#
# 재홍 승인과 AI Studio 확인(결제 계정 미연결, 임베딩 하루 요청 한도) 뒤에만 등록한다.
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
    schtasks /Delete /TN $name /F
    exit $LASTEXITCODE
}
if (-not $Confirmed -or $Rpd -le 0) {
    Write-Output "등록 거부: -Confirmed(결제 미연결 확인 날짜)와 -Rpd(AI Studio 하루 요청 한도)가 필요합니다."
    exit 1
}
$start = "C:\develop\AIPM8~1\scripts\lake_start.ps1"
$batch = "run --free-tier-confirmed $Confirmed --rpd $Rpd --rpm $Rpm --tpm $Tpm --window 01-07"
$tr = "powershell -NoProfile -ExecutionPolicy Bypass -File $start `"$batch`""
schtasks /Create /TN $name /SC DAILY /ST 01:00 /TR $tr /F

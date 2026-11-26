# CP6 self-check: 4 lệnh tự kiểm, chỉ in mã HTTP (không in key).
# Chạy từ gốc repo:
#   Railway: powershell -ExecutionPolicy Bypass -File .\cp6_selfcheck.ps1
#            (key đọc từ .env.railway, file đã nằm trong .gitignore)
#   Render : powershell -ExecutionPolicy Bypass -File .\cp6_selfcheck.ps1 -Base https://xxx.onrender.com
#            (script hỏi key, gõ/dán vào sẽ không hiện ra màn hình)
param(
    [string]$Base = "https://agent-production-fceb976e.up.railway.app",
    [string]$KeyFile = ""
)

$BASE = $Base.TrimEnd('/')
$isRailwayDefault = $BASE -eq "https://agent-production-fceb976e.up.railway.app"
if (-not $KeyFile -and $isRailwayDefault) { $KeyFile = Join-Path $PSScriptRoot ".env.railway" }

if ($KeyFile) {
    $keyLine = Get-Content -Path $KeyFile -TotalCount 1
    $AGENT_API_KEY = $keyLine -replace '^AGENT_API_KEY=', ''
    $keySource = "doc tu $(Split-Path $KeyFile -Leaf)"
} else {
    $secure = Read-Host "Dan AGENT_API_KEY (se khong hien ra)" -AsSecureString
    $AGENT_API_KEY = [Runtime.InteropServices.Marshal]::PtrToStringAuto(
        [Runtime.InteropServices.Marshal]::SecureStringToBSTR($secure))
    $keySource = "nhap tay"
}
$body = '{\"question\":\"Hello\"}'

Write-Host ""
Write-Host "BASE = $BASE"
Write-Host "AGENT_API_KEY = ***** (an, $keySource)"
Write-Host ""

Write-Host "1) GET  /health                  -> mong doi 200 : " -NoNewline
curl.exe -sS -o NUL -w "%{http_code}`n" --max-time 90 "$BASE/health"

Write-Host "2) GET  /ready                   -> mong doi 200 : " -NoNewline
curl.exe -sS -o NUL -w "%{http_code}`n" "$BASE/ready"

Write-Host "3) POST /ask  (khong co key)     -> mong doi 401 : " -NoNewline
curl.exe -sS -o NUL -w "%{http_code}`n" -X POST "$BASE/ask" -H "Content-Type: application/json" -d $body

Write-Host "4) POST /ask  (X-API-Key dung)   -> mong doi 200 : " -NoNewline
curl.exe -sS -o NUL -w "%{http_code}`n" -X POST "$BASE/ask" -H "Content-Type: application/json" -H "X-API-Key: $AGENT_API_KEY" -d $body

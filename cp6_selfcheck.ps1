# CP6 self-check: 4 lệnh tự kiểm, chỉ in mã HTTP (không in key).
# Chạy từ gốc repo:  powershell -ExecutionPolicy Bypass -File .\cp6_selfcheck.ps1
# Key đọc từ .env.railway (file đã nằm trong .gitignore).

$BASE = "https://agent-production-fceb976e.up.railway.app"
$keyLine = Get-Content -Path (Join-Path $PSScriptRoot ".env.railway") -TotalCount 1
$AGENT_API_KEY = $keyLine -replace '^AGENT_API_KEY=', ''
$body = '{\"question\":\"Hello\"}'

Write-Host "BASE = $BASE"
Write-Host "AGENT_API_KEY = ***** (an, doc tu .env.railway)"
Write-Host ""

Write-Host "1) GET  /health                  -> mong doi 200 : " -NoNewline
curl.exe -sS -o NUL -w "%{http_code}`n" "$BASE/health"

Write-Host "2) GET  /ready                   -> mong doi 200 : " -NoNewline
curl.exe -sS -o NUL -w "%{http_code}`n" "$BASE/ready"

Write-Host "3) POST /ask  (khong co key)     -> mong doi 401 : " -NoNewline
curl.exe -sS -o NUL -w "%{http_code}`n" -X POST "$BASE/ask" -H "Content-Type: application/json" -d $body

Write-Host "4) POST /ask  (X-API-Key dung)   -> mong doi 200 : " -NoNewline
curl.exe -sS -o NUL -w "%{http_code}`n" -X POST "$BASE/ask" -H "Content-Type: application/json" -H "X-API-Key: $AGENT_API_KEY" -d $body

# =====================================================================
# 논리 탭(투자 논리 랩) 매일 갱신 - run_rs_daily.ps1 이 평일 09:30 RS 갱신 뒤에 부른다.
#  - thesis-lab\build_thesis.py --daily : 전 거래일 KRX 종가·RS + 리포트·뉴스·수급·공시로 docs\thesis_data.js 재생성.
#    컨센서스·업종 분류는 금요일 주간 CSV 값. 오늘 이미 만들었으면 건너뛴다.
#  - 커밋은 docs\thesis_data.js 한 파일만(add -A 금지).
#  - 손으로 돌릴 때: powershell -ExecutionPolicy Bypass -File run_thesis_daily.ps1
# =====================================================================
$proj = 'C:\Users\SAMSUNG\Desktop\클로드코드'
$py   = 'C:\Users\SAMSUNG\AppData\Local\Programs\Python\Python311\python.exe'
Set-Location $proj

# --- branch guard: never -f (2026-09-15 편집 유실 사고) ---
if ((git rev-parse --abbrev-ref HEAD 2>$null) -ne 'main') { exit 1 }

[Console]::OutputEncoding = [Text.Encoding]::UTF8
$env:PYTHONUTF8       = '1'
$env:PYTHONIOENCODING = 'utf-8'

$logDir = Join-Path $proj 'logs'
if (-not (Test-Path $logDir)) { New-Item -ItemType Directory -Path $logDir | Out-Null }
$log = Join-Path $logDir ("thesisdaily_{0:yyyyMMdd_HHmmss}.log" -f (Get-Date))
function Write-Log($m) { "$((Get-Date).ToString('yyyy-MM-dd HH:mm:ss')) $m" | Add-Content -Path $log -Encoding UTF8 }

try {
    Write-Log 'thesis build start'
    Set-Location (Join-Path $proj 'thesis-lab')
    & $py -X utf8 -u 'build_thesis.py' '--daily' 2>&1 | Add-Content -Path $log -Encoding UTF8
    $rc = $LASTEXITCODE
    Set-Location $proj
    if ($rc -ne 0) { Write-Log "ERROR: build_thesis exit $rc - page kept as is"; exit 1 }

    # wait while other scheduled git automations are running (max 6 min)
    for ($i = 0; $i -lt 36; $i++) {
        $busy = $false
        foreach ($tn in @('크립토모니터_1100_수집', 'ExportFlashDaily', 'ExportAlphaMonthly', 'QuantDataWeekly')) {
            $t = Get-ScheduledTask -TaskName $tn -ErrorAction SilentlyContinue
            if ($t -and $t.State -eq 'Running') { $busy = $true }
        }
        if (-not $busy) { break }
        Write-Log 'waiting for other git tasks to finish...'
        Start-Sleep -Seconds 10
    }

    git add docs/thesis_data.js 2>&1 | Add-Content -Path $log -Encoding UTF8
    git diff --staged --quiet -- docs/thesis_data.js
    if ($LASTEXITCODE -eq 0) { Write-Log 'OK: no data change, nothing to push'; exit 0 }
    git commit -m ("thesis: {0:yyyy-MM-dd} 논리 탭 매일 갱신" -f (Get-Date)) -- docs/thesis_data.js 2>&1 | Add-Content -Path $log -Encoding UTF8
    if ($LASTEXITCODE -ne 0) { Write-Log 'ERROR: git commit failed'; exit 1 }
    git pull --rebase --autostash -X theirs origin main 2>&1 | Add-Content -Path $log -Encoding UTF8
    if ($LASTEXITCODE -ne 0) { Write-Log 'ERROR: pull --rebase failed - manual check needed'; exit 1 }
    git push origin main 2>&1 | Add-Content -Path $log -Encoding UTF8
    if ($LASTEXITCODE -ne 0) { Write-Log 'ERROR: git push failed'; exit 1 }
    Write-Log 'OK: pushed thesis data'
    exit 0
}
catch {
    Write-Log "ERROR: $($_.Exception.Message)"
    exit 1
}

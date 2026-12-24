# =====================================================================
# Export momentum monthly update (Windows Task Scheduler: ExportAlphaMonthly)
#  - Trigger: day 16..31 of every month 09:40. The script itself decides:
#    before day 16 -> skip, both sources already at last month -> skip,
#    last month not published yet -> exit and retry on the next day.
#    So real work normally happens once, on day 16.
#  - Why a multi-day trigger: customs publishes around day 15 (later when it
#    falls on a holiday), and catch-up after modern standby is unreliable.
#  - Steps: export-alpha\update_monthly.py (customs HS + BOK ECOS -> screener
#    data, Telegram summary once per month) -> publish.py copies the two data
#    files to docs\ (AlphaNote analysis tab 'export.html') -> commit + push.
#    factor-lab-v2 is a frozen snapshot and is not touched.
#  - Git rules follow run_market.ps1: never checkout -f, never add -A.
#    Only docs\export_hs.js, export_data.js and export_flash.js are staged, and the
#    branch is touched only when there is something to publish.
#  - Log: logs\exportalpha_<timestamp>.log. ASCII-only comments; saved with BOM.
# =====================================================================

$proj = 'C:\Users\SAMSUNG\Desktop\클로드코드'
$py   = 'C:\Users\SAMSUNG\AppData\Local\Programs\Python\Python311\python.exe'

[Console]::OutputEncoding = [Text.Encoding]::UTF8
$env:PYTHONUTF8       = '1'
$env:PYTHONIOENCODING = 'utf-8'

$logDir = Join-Path $proj 'logs'
if (-not (Test-Path $logDir)) { New-Item -ItemType Directory -Path $logDir | Out-Null }
$log = Join-Path $logDir ("exportalpha_{0:yyyyMMdd_HHmmss}.log" -f (Get-Date))
function Write-Log($m) { "$((Get-Date).ToString('yyyy-MM-dd HH:mm:ss')) $m" | Add-Content -Path $log -Encoding UTF8 }

$ea = Join-Path $proj 'export-alpha'
Set-Location $ea
& $py -X utf8 -u 'update_monthly.py' @args 2>&1 | Add-Content -Path $log -Encoding UTF8
$rc = $LASTEXITCODE
Write-Log "update_monthly exit $rc"

# --- publish to AlphaNote (only when the docs copies would change) ---
& $py -X utf8 -u 'publish.py' --check 2>&1 | Add-Content -Path $log -Encoding UTF8
$need = $LASTEXITCODE
if ($need -eq 0) { Write-Log 'publish: docs already current'; exit $rc }
if ($need -ne 3) { Write-Log "ERROR: publish --check exit $need"; exit 1 }

Set-Location $proj
# wait while another git process is running (max 5 min)
for ($i = 0; $i -lt 30; $i++) {
    $busy = [bool](Get-Process git -ErrorAction SilentlyContinue) -or (Test-Path (Join-Path $proj '.git\index.lock'))
    if (-not $busy) { break }
    if ($i -eq 0) { Write-Log 'waiting for other git work to finish...' }
    Start-Sleep -Seconds 10
}

# branch guard: automation works on main. No -f: a forced checkout discards
# uncommitted edits. If the switch is blocked, stop without touching anything.
if (Test-Path (Join-Path $proj '.git/rebase-merge')) { git rebase --quit 2>$null }
$branch = (git rev-parse --abbrev-ref HEAD 2>$null)
if ($branch -ne 'main') {
    git checkout main 2>$null | Out-Null
    if ((git rev-parse --abbrev-ref HEAD 2>$null) -ne 'main') {
        Write-Log "ERROR: branch '$branch' -> main failed (uncommitted edits in the way?) - publish skipped, nothing discarded"
        exit 1
    }
}

& $py -X utf8 -u (Join-Path $ea 'publish.py') 2>&1 | Add-Content -Path $log -Encoding UTF8
if ($LASTEXITCODE -ne 0) { Write-Log "ERROR: publish exit $LASTEXITCODE"; exit 1 }

git add -- docs/export_hs.js docs/export_data.js docs/export_flash.js docs/export_profit.js 2>&1 | Add-Content -Path $log -Encoding UTF8
git diff --staged --quiet -- docs/export_hs.js docs/export_data.js docs/export_flash.js docs/export_profit.js
if ($LASTEXITCODE -eq 0) { Write-Log 'publish: nothing staged'; exit $rc }

git commit -m ("export: {0:yyyy-MM-dd} 수출 모멘텀 데이터 갱신" -f (Get-Date)) -- docs/export_hs.js docs/export_data.js docs/export_flash.js docs/export_profit.js 2>&1 | Add-Content -Path $log -Encoding UTF8
if ($LASTEXITCODE -ne 0) { Write-Log 'ERROR: git commit failed'; exit 1 }
# 겹치면 10·20·30초 뒤 다시(최대 4회) - git_sync.ps1
. (Join-Path $proj 'git_sync.ps1')
if (-not (Sync-Push -Log $log -Resolve docs/export_hs.js, docs/export_data.js, docs/export_flash.js, docs/export_profit.js -Autostash)) { exit 1 }
Write-Log 'OK: pushed export data'
exit $rc

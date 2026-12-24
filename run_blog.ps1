# =====================================================================
# Daily blog (investment strategy) sync for Windows Task Scheduler
#  - Every day 17:30 KST: scrape new posts from the Naver blog,
#    rebuild the strategy pages/hub, then commit & push.
#  - The push triggers the daily-insights workflow (paths: blog/**,
#    docs/**), which redeploys the GitHub Pages site.
#  - ASCII-only on purpose: powershell.exe 5.1 misreads BOM-less UTF-8.
#    Paths come from $PSScriptRoot, never hard-coded.
# =====================================================================

$proj = $PSScriptRoot
Set-Location $proj

# --- 브랜치 가드: 자동화는 항상 main 기준 (실습 브랜치에 있으면 전환) ---
# -f 금지: `checkout -f main` 은 이미 main 이어도 미커밋 수정을 전부 버린다
# (2026-09-15 docs/market.html 유실 실사고). 전환이 막히면 건드리지 않고 중단한다.
if (Test-Path (Join-Path $proj '.git/rebase-merge')) { git rebase --quit 2>$null }
$branch = (git rev-parse --abbrev-ref HEAD 2>$null)
if ($branch -ne 'main') {
    git checkout main 2>$null | Out-Null
    if ((git rev-parse --abbrev-ref HEAD 2>$null) -ne 'main') {
        "$((Get-Date).ToString('yyyy-MM-dd HH:mm:ss')) [blog] branch '$branch' -> main FAILED (uncommitted edits in the way?) - abort, nothing discarded" |
            Add-Content -Path (Join-Path $proj 'logs\branch_guard.log') -Encoding UTF8 -ErrorAction SilentlyContinue
        exit 1
    }
}

[Console]::OutputEncoding = [Text.Encoding]::UTF8
$env:PYTHONUTF8       = '1'
$env:PYTHONIOENCODING = 'utf-8'
$py = 'C:\Users\SAMSUNG\AppData\Local\Programs\Python\Python311\python.exe'

$logDir = Join-Path $proj 'logs'
if (-not (Test-Path $logDir)) { New-Item -ItemType Directory -Path $logDir | Out-Null }
$log = Join-Path $logDir ("blog_{0:yyyyMMdd_HHmmss}.log" -f (Get-Date))
function Write-Log($m) { "$((Get-Date).ToString('yyyy-MM-dd HH:mm:ss')) $m" | Add-Content -Path $log -Encoding UTF8 }

try {
    Write-Log 'scrape_blog.py start'
    & $py -u (Join-Path $proj 'scrape_blog.py') 2>&1 | Add-Content -Path $log -Encoding UTF8
    if ($LASTEXITCODE -ne 0) { Write-Log "ERROR: scrape_blog exit $LASTEXITCODE"; exit 1 }

    & $py -u (Join-Path $proj 'make_blog.py') 2>&1 | Add-Content -Path $log -Encoding UTF8
    if ($LASTEXITCODE -ne 0) { Write-Log "ERROR: make_blog exit $LASTEXITCODE"; exit 1 }

    git add blog docs 2>&1 | Add-Content -Path $log -Encoding UTF8
    git diff --staged --quiet
    if ($LASTEXITCODE -ne 0) {
        git commit -m ("blog: {0:yyyy-MM-dd} auto update" -f (Get-Date)) 2>&1 | Add-Content -Path $log -Encoding UTF8
        # generated files may conflict with bot commits; prefer our fresh build
        # 겹치면 10·20·30초 뒤 다시(최대 4회) - git_sync.ps1
        . (Join-Path $proj 'git_sync.ps1')
        if (-not (Sync-Push -Log $log -Resolve .)) { exit 1 }
        Write-Log 'OK: pushed new blog content'
    }
    else {
        Write-Log 'OK: no new posts, nothing to push'
    }
    exit 0
}
catch {
    Write-Log "ERROR: $($_.Exception.Message)"
    exit 1
}

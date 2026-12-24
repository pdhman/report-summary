# =====================================================================
# 매물 지도 주간 갱신 + 알파노트 게시 (Windows 작업 스케줄러용)
#  - 작업명 매물지도_월0940_주간 : 매주 월요일 09:40 한 번.
#    월요일에 PC 가 꺼져 있었으면 다음에 켜졌을 때 한 번 돈다(놓친 실행 따라잡기).
#  - 월요일에 도는 이유: KRX 가 하루치 자료를 다음 날 아침에 내므로 금요일 종가는 월요일에야 받을 수 있다.
#    금요일이 휴장이었으면 그 전 거래일 종가까지가 저절로 담긴다.
#  - 갱신: supply-map\weekly.py → fetch_data.py (KRX·한투·네이버·DART, 2~4분) → docs\supply\ 사본
#    → 커밋·푸시(=배포). 알파노트 분석 › 메모리 › '매물 지도' 탭이 이 사본을 읽는다.
#  - git 단계는 갱신이 실패한 회차에도 실행한다 — 앞 회차에서 못 올린 커밋이 있으면 올린다.
#  - 이 파일은 UTF-8 BOM 으로 저장해야 한다(작업 스케줄러의 PowerShell 5.1 이 한글 경로를 깨뜨림).
#  - 수동 실행도 같은 명령(날짜와 상관없이 지금 받을 수 있는 최근 거래일까지 갱신).
# =====================================================================
param()

$proj = $PSScriptRoot
Set-Location $proj

# --- 브랜치 가드: 자동화는 항상 main 기준 (-f 금지: 미커밋 수정 유실 방지, run_market.ps1 과 같은 패턴) ---
if (Test-Path (Join-Path $proj '.git/rebase-merge')) { git rebase --quit 2>$null }
$branch = (git rev-parse --abbrev-ref HEAD 2>$null)
if ($branch -ne 'main') {
    git checkout main 2>$null | Out-Null
    if ((git rev-parse --abbrev-ref HEAD 2>$null) -ne 'main') {
        "$((Get-Date).ToString('yyyy-MM-dd HH:mm:ss')) [supply-map] branch '$branch' -> main FAILED (uncommitted edits in the way?) - abort, nothing discarded" |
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
$log = Join-Path $logDir ("supply_map_{0:yyyyMMdd}.log" -f (Get-Date))
function Write-Log($m) { "$((Get-Date).ToString('yyyy-MM-dd HH:mm:ss')) $m" | Add-Content -Path $log -Encoding UTF8 }

$files = @('docs/supply/index.html', 'docs/supply/data.js', 'docs/supply/model.js')
try {
    Write-Log 'start'
    & $py -X utf8 -u (Join-Path $proj 'supply-map\weekly.py') 2>&1 | Add-Content -Path $log -Encoding UTF8
    $rc = $LASTEXITCODE
    if ($rc -ne 0) { Write-Log "ERROR: weekly exit $rc (git step still runs)" }

    # 게시 파일 세 개만 올린다(add -A·add docs 금지: 다른 작업의 미완성 변경이 섞이지 않게)
    git add -- $files 2>&1 | Add-Content -Path $log -Encoding UTF8
    git diff --staged --quiet -- $files
    if ($LASTEXITCODE -ne 0) {
        git commit -m ("supply-map: {0:yyyy-MM-dd} 매물 지도 주간 갱신" -f (Get-Date)) -- $files 2>&1 | Add-Content -Path $log -Encoding UTF8
    }
    # 로컬에만 있는 커밋(이번 것 또는 앞 회차에서 푸시 실패한 것)이 있으면 올린다
    git fetch origin main 2>&1 | Add-Content -Path $log -Encoding UTF8
    $ahead = (git rev-list --count origin/main..HEAD -- $files 2>$null)
    if ([int]$ahead -gt 0) {
        # 겹치면 10·20·30초 뒤 다시(최대 4회) - git_sync.ps1
        . (Join-Path $proj 'git_sync.ps1')
        if (-not (Sync-Push -Log $log -Resolve . -Autostash)) { exit 1 }
        Write-Log 'OK: pushed supply map'
    }
    else {
        Write-Log 'OK: nothing to push'
    }
    exit $rc
}
catch {
    Write-Log "ERROR: $($_.Exception.Message)"
    exit 1
}

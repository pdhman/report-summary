# =====================================================================
# RS 스크리너 매일 갱신 (작업 스케줄러: RS일일_1930_갱신, 평일 09:30 — 2026-12-16 변경, 이름만 1930)
#  - quant-data\rs_daily.py : KRX 일괄 시세(유가증권·코스닥·ETF)로 가격만 새로 받아
#    docs\rs_data.js 를 다시 만든다. 분류(섹터·업종·테마)는 금요일 주간 CSV 를 쓴다.
#  - 이미 그 거래일로 만들었으면 아무것도 안 한다 → 하루 두 번 돌아도 안전.
#  - 끝나면 run_thesis_daily.ps1 로 논리 탭(docs\thesis_data.js)까지 이어서 갱신한다.
#  - KRX 는 당일 시세를 저녁~다음 날 아침에 올린다 → 아침 실행이 전 거래일 종가를 쓴다.
#  - 09:30 인 이유: PC 가 8시 55분쯤 깨어나 08:30 예약은 늘 놓쳤고 따라잡기도 안 되는 날이 있었다(12-16).
#  - 홈 카드(index.html)도 재생성. make_summary 가 leverage.html 등도 다시 쓰므로 docs 아래 추적 파일만 스테이징(git add -u docs, 새 파일·add -A 금지).
# =====================================================================
$proj = 'C:\Users\SAMSUNG\Desktop\클로드코드'
$py   = 'C:\Users\SAMSUNG\AppData\Local\Programs\Python\Python311\python.exe'
Set-Location $proj

if ((git config gc.auto) -ne '0') { git config gc.auto 0 }

# --- branch guard: never -f (2026-09-15 편집 유실 사고) ---
if (Test-Path (Join-Path $proj '.git/rebase-merge')) { git rebase --quit 2>$null }
$branch = (git rev-parse --abbrev-ref HEAD 2>$null)
if ($branch -ne 'main') {
    git checkout main 2>$null | Out-Null
    if ((git rev-parse --abbrev-ref HEAD 2>$null) -ne 'main') {
        "$((Get-Date).ToString('yyyy-MM-dd HH:mm:ss')) [rs_daily] branch '$branch' -> main FAILED - abort, nothing discarded" |
            Add-Content -Path (Join-Path $proj 'logs\branch_guard.log') -Encoding UTF8 -ErrorAction SilentlyContinue
        exit 1
    }
}

[Console]::OutputEncoding = [Text.Encoding]::UTF8
$env:PYTHONUTF8       = '1'
$env:PYTHONIOENCODING = 'utf-8'

$logDir = Join-Path $proj 'logs'
if (-not (Test-Path $logDir)) { New-Item -ItemType Directory -Path $logDir | Out-Null }
$log = Join-Path $logDir ("rsdaily_{0:yyyyMMdd_HHmmss}.log" -f (Get-Date))
function Write-Log($m) { "$((Get-Date).ToString('yyyy-MM-dd HH:mm:ss')) $m" | Add-Content -Path $log -Encoding UTF8 }
# git 충돌 문구가 남은 docs 추적 파일 목록. 다른 세션의 pull --autostash 가 겹치면 생긴다(2026-12-17 홈·레버리지에 그대로 게시된 사고).
function Get-ConflictDocs { @(git -c core.quotepath=off grep -lI -e '^<<<<<<< ' -e '^>>>>>>> ' -- docs 2>$null) }

try {
    # 주간 수집(QuantDataWeekly)이 돌고 있으면 끝날 때까지 기다린다(최대 60분) — 같은 rs_data.js 를 쓴다
    for ($i = 0; $i -lt 360; $i++) {
        $t = Get-ScheduledTask -TaskName 'QuantDataWeekly' -ErrorAction SilentlyContinue
        if (-not ($t -and $t.State -eq 'Running')) { break }
        if ($i -eq 0) { Write-Log 'waiting for QuantDataWeekly...' }
        Start-Sleep -Seconds 10
    }

    Write-Log 'rs_daily start'
    Set-Location (Join-Path $proj 'quant-data')
    & $py -X utf8 -u 'rs_daily.py' 2>&1 | Add-Content -Path $log -Encoding UTF8
    if ($LASTEXITCODE -ne 0) { Write-Log "ERROR: rs_daily exit $LASTEXITCODE"; exit 1 }
    Set-Location $proj

    # 홈 RS 카드(테마 1W·ETF)도 새 데이터로 — index.html 재생성
    & $py -u -c "import make_summary; make_summary.build()" 2>&1 | Add-Content -Path $log -Encoding UTF8

    # 다른 git 자동화가 돌고 있으면 기다린다(최대 6분)
    for ($i = 0; $i -lt 36; $i++) {
        $busy = $false
        foreach ($tn in @('크립토모니터_2000_수집', '투자전략_1730_수집', '시장레버리지_1730_수집', '한국사이클_1745_생성', 'ExportFlashDaily', 'QuantDataWeekly')) {
            $t = Get-ScheduledTask -TaskName $tn -ErrorAction SilentlyContinue
            if ($t -and $t.State -eq 'Running') { $busy = $true }
        }
        if (-not $busy) { break }
        Write-Log 'waiting for other git tasks to finish...'
        Start-Sleep -Seconds 10
    }

    # 충돌 문구 검사: 있으면 홈·레버리지 페이지를 한 번 다시 만들고, 그래도 남으면 아무것도 올리지 않는다
    $bad = Get-ConflictDocs
    if ($bad.Count) {
        Write-Log "WARN: conflict markers in $($bad -join ', ') - rebuilding once"
        & $py -u -c "import make_summary; make_summary.build()" 2>&1 | Add-Content -Path $log -Encoding UTF8
        $bad = Get-ConflictDocs
        if ($bad.Count) {
            Write-Log "ERROR: conflict markers still in $($bad -join ', ') - nothing committed, manual check needed"
            exit 1
        }
        Write-Log 'OK: conflict markers cleared by rebuild'
    }

    git add -u docs 2>&1 | Add-Content -Path $log -Encoding UTF8
    git diff --staged --quiet
    if ($LASTEXITCODE -ne 0) {
        git commit -m ("rs: {0:yyyy-MM-dd} 매일 RS 갱신 (KRX 일괄 시세)" -f (Get-Date)) 2>&1 | Add-Content -Path $log -Encoding UTF8
        git pull --rebase -X theirs origin main 2>&1 | Add-Content -Path $log -Encoding UTF8
        if ($LASTEXITCODE -ne 0) {
            if (Test-Path (Join-Path $proj '.git/rebase-merge')) {
                git checkout --theirs -- docs 2>&1 | Add-Content -Path $log -Encoding UTF8
                git add -u docs 2>&1 | Add-Content -Path $log -Encoding UTF8
                git -c core.editor=true rebase --continue 2>&1 | Add-Content -Path $log -Encoding UTF8
            }
            else { Write-Log 'ERROR: pull --rebase failed before rebase started - manual check needed'; exit 1 }
        }
        git push origin main 2>&1 | Add-Content -Path $log -Encoding UTF8
        if ($LASTEXITCODE -ne 0) { Write-Log 'ERROR: git push failed'; exit 1 }
        Write-Log 'OK: pushed rs data'
    }
    else { Write-Log 'OK: no data change, nothing to push' }

    # 논리 탭(thesis-lab): RS 를 먼저 올린 뒤 이어서 만든다. 6~14분 걸리므로 별도 커밋(그동안 docs 를 더럽히지 않는다).
    Write-Log 'thesis daily start'
    & (Join-Path $proj 'run_thesis_daily.ps1')
    Write-Log "thesis daily exit $LASTEXITCODE"
    exit $LASTEXITCODE
}
catch {
    Write-Log "ERROR: $($_.Exception.Message)"
    exit 1
}

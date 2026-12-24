# =====================================================================
# SEPA·VCP 유사도 — 알파노트 종목탐색 › SEPA·VCP 평일 자동 갱신 (Windows 작업 스케줄러용)
#  - 작업명 SEPA_1705_게시
#    · 평일 17:05 — 차트데이터_1620_수집(약 35분)이 끝난 뒤
#    · 평일 17:50 — 17:05 에 자료가 늦었거나 PC 가 절전이라 놓쳤을 때의 재시도
#  - 같은 기준일을 두 번 만들지 않는다. 판단은 sepa\publish.py --if-new 가 한다
#    (docs\sepa_data.js 의 기준일과 일봉 캐시의 마지막 날짜가 같으면 조용히 건너뜀 → 휴장일·재시도 무해).
#  - quant-data\cache\ohlcv_full.parquet 를 읽기만 한다. 생산자는 차트데이터_1620_수집 —
#    그 작업이 돌고 있으면 끝날 때까지 최대 30분 기다린다.
#  - 결과: docs\sepa.html · docs\sepa_data.js (공개 페이지) → 이 두 파일만 커밋·푸시(=배포)
#          → 텔레그램 개인 대화방(dm)에 요약 한 통(70점 이상 종목 수 · 상위 30 새로 진입 · 상위 5). 채널은 공개라 보내지 않는다.
#  - 추적 파일이 '수정됨' 상태로 머무는 시간을 줄이려고, 다른 git 자동화가 끝난 것을 확인한 뒤에 생성한다
#    (시장레버리지_1730 은 미커밋 수정이 있으면 pull 이 실패한다).
#  - git 단계는 publish 가 건너뛴 회차에도 실행한다 — 앞 회차에서 푸시가 실패했으면 이번에 올린다.
#  - 이 파일은 UTF-8 BOM 으로 저장해야 한다(작업 스케줄러의 PowerShell 5.1 이 한글 경로를 깨뜨림).
# =====================================================================

$proj = $PSScriptRoot
Set-Location $proj

# --- 브랜치 가드: 자동화는 항상 main 기준 (-f 금지: 미커밋 수정 유실 방지, run_market.ps1 과 같은 패턴) ---
if (Test-Path (Join-Path $proj '.git/rebase-merge')) { git rebase --quit 2>$null }
$branch = (git rev-parse --abbrev-ref HEAD 2>$null)
if ($branch -ne 'main') {
    git checkout main 2>$null | Out-Null
    if ((git rev-parse --abbrev-ref HEAD 2>$null) -ne 'main') {
        "$((Get-Date).ToString('yyyy-MM-dd HH:mm:ss')) [sepa] branch '$branch' -> main FAILED (uncommitted edits in the way?) - abort, nothing discarded" |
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
$log = Join-Path $logDir ("sepa_{0:yyyyMMdd_HHmmss}.log" -f (Get-Date))
function Write-Log($m) { "$((Get-Date).ToString('yyyy-MM-dd HH:mm:ss')) $m" | Add-Content -Path $log -Encoding UTF8 }

try {
    # 1) 일봉 수집이 돌고 있으면 끝날 때까지 대기(최대 30분). 그래도 안 끝나면 다음 회차에 맡긴다
    for ($i = 0; $i -lt 180; $i++) {
        $t = Get-ScheduledTask -TaskName '차트데이터_1620_수집' -ErrorAction SilentlyContinue
        if (-not $t -or $t.State -ne 'Running') { break }
        if ($i -eq 0) { Write-Log 'waiting for chart-data task...' }
        Start-Sleep -Seconds 10
    }
    if ($i -ge 180) { Write-Log 'SKIP: chart-data task still running - next trigger will retry'; exit 0 }

    # 2) 같은 시간대 git 자동화가 끝날 때까지 대기(최대 40분). 그래도 안 끝나면 다음 회차에 맡긴다
    $gitTasks = @('시장건전성_1635_수집', 'QuantDataWeekly', 'QuantDataMonthEnd', '수급동향_1540_수집', '주도섹터_필터링_매일1530',
                  '투자전략_1730_수집', '시장레버리지_1730_수집', '한국사이클_1745_생성', '스페란데오_금1645_주간', 'TD시퀀셜_1545_알림')
    for ($i = 0; $i -lt 240; $i++) {
        $busy = $false
        foreach ($tn in $gitTasks) {
            $t = Get-ScheduledTask -TaskName $tn -ErrorAction SilentlyContinue
            if ($t -and $t.State -eq 'Running') { $busy = $true }
        }
        if (-not $busy) { break }
        if ($i -eq 0) { Write-Log 'waiting for other git tasks to finish...' }
        Start-Sleep -Seconds 10
    }
    if ($i -ge 240) { Write-Log 'SKIP: other git tasks still running - next trigger will retry'; exit 0 }

    # 3) 새 거래일 자료가 있으면 점수 계산 + 게시 파일 생성
    Write-Log 'publish start'
    & $py -X utf8 -u (Join-Path $proj 'sepa\publish.py') --if-new 2>&1 | Add-Content -Path $log -Encoding UTF8
    if ($LASTEXITCODE -ne 0) { Write-Log "ERROR: publish exit $LASTEXITCODE"; exit 1 }

    # 4) 게시 파일 두 개만 올린다(add -A·add docs 금지: 다른 작업의 미완성 변경이 섞이지 않게)
    git add -- docs/sepa.html docs/sepa_data.js 2>&1 | Add-Content -Path $log -Encoding UTF8
    git diff --staged --quiet -- docs/sepa.html docs/sepa_data.js
    if ($LASTEXITCODE -ne 0) {
        git commit -m ("sepa: {0:yyyy-MM-dd} SEPA·VCP 유사도 갱신" -f (Get-Date)) -- docs/sepa.html docs/sepa_data.js 2>&1 | Add-Content -Path $log -Encoding UTF8
    }
    # 로컬에만 있는 커밋(이번 것 또는 앞 회차에서 푸시 실패한 것)이 있으면 올린다
    git fetch origin main 2>&1 | Add-Content -Path $log -Encoding UTF8
    $ahead = (git rev-list --count origin/main..HEAD -- docs/sepa.html docs/sepa_data.js 2>$null)
    if ([int]$ahead -gt 0) {
        # 겹치면 10·20·30초 뒤 다시(최대 4회) - git_sync.ps1
        . (Join-Path $proj 'git_sync.ps1')
        if (-not (Sync-Push -Log $log -Resolve . -Autostash)) { exit 1 }
        Write-Log 'OK: pushed sepa page'
    }
    else {
        Write-Log 'OK: nothing to push'
    }

    # 5) 텔레그램 요약(개인 대화방만) — 사이트에 올라간 뒤에 보낸다(링크가 살아 있도록).
    #    기준일마다 한 번만 보낸다. 판단은 publish.py --notify (sepa\data\publish_history.json 의 발송 표시)
    & $py -X utf8 -u (Join-Path $proj 'sepa\publish.py') --notify 2>&1 | Add-Content -Path $log -Encoding UTF8
    if ($LASTEXITCODE -ne 0) { Write-Log "ERROR: notify exit $LASTEXITCODE"; exit 1 }
    exit 0
}
catch {
    Write-Log "ERROR: $($_.Exception.Message)"
    exit 1
}

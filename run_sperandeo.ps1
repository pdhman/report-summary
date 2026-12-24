# =====================================================================
# 스페란데오 주간 대시보드 + 알파노트 게시 + 텔레그램 DM (Windows 작업 스케줄러용)
#  - 작업명 스페란데오_금1645_주간
#    · 금요일 16:45 부터 30분 간격 3회(16:45·17:15·17:45) — 차트데이터가 늦거나 절전으로 한 번 놓쳐도 다시 시도
#    · 월요일 09:05 — 금요일에 PC 가 꺼져 있었을 때의 보충
#  - 같은 주에 두 번 보내지 않는다. 판단은 sperandeo\weekly.py 가 한다
#    (sperandeo\weekly_state.json 에 발송한 주를 기록, 주중이거나 금요일 일봉이 아직 없으면 조용히 건너뜀).
#  - quant-data\cache\ohlcv_full.parquet 를 읽기만 한다. 생산자는 차트데이터_1620_수집 —
#    그 작업이 돌고 있으면 끝날 때까지 최대 20분 기다린다.
#  - 결과: sperandeo\dashboard.html(PC 전용, 보유 ★ 포함)
#          docs\sperandeo.html · docs\sperandeo_data.js(알파노트 종목탐색 › 스페란데오, 공개 — 보유 표시 없음)
#          → 커밋·푸시(=배포) + 개인 대화방(dm) 발송. 채널은 공개라 보내지 않는다.
#  - git 단계는 weekly.py 가 건너뛴 회차에도 실행한다 — 앞 회차에서 발송은 됐는데 푸시가 실패했으면
#    다음 회차가 남은 변경을 올린다.
#  - 이 파일은 UTF-8 BOM 으로 저장해야 한다(작업 스케줄러의 PowerShell 5.1 이 한글 경로를 깨뜨림).
#  - -Daily: 평일 매일 갱신용(작업명 스페란데오_평일1645_매일, 월~목 16:45). '최근 5거래일' 신호로
#    대시보드·알파노트만 갱신하고 텔레그램·주간 기록은 건드리지 않는다. 금요일은 위 주간 실행이 맡는다.
#  - -Force: 금요일이 휴장인 주에 마지막 거래일(예: 목요일) 저녁 직접 실행용(2026-12-24~). weekly.py --force 로
#    '금요일 일봉 도착' 확인을 건너뛰고 그날 종가로 주간 마감·발송한다. 발송한 주는 기록되므로 이후 정규 회차는 건너뛴다.
# =====================================================================
param([switch]$Daily, [switch]$Force)

$proj = $PSScriptRoot
Set-Location $proj

# --- 브랜치 가드: 자동화는 항상 main 기준 (-f 금지: 미커밋 수정 유실 방지, run_market.ps1 과 같은 패턴) ---
if (Test-Path (Join-Path $proj '.git/rebase-merge')) { git rebase --quit 2>$null }
$branch = (git rev-parse --abbrev-ref HEAD 2>$null)
if ($branch -ne 'main') {
    git checkout main 2>$null | Out-Null
    if ((git rev-parse --abbrev-ref HEAD 2>$null) -ne 'main') {
        "$((Get-Date).ToString('yyyy-MM-dd HH:mm:ss')) [sperandeo] branch '$branch' -> main FAILED (uncommitted edits in the way?) - abort, nothing discarded" |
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
$log = Join-Path $logDir ("sperandeo{0}_{1:yyyyMMdd_HHmmss}.log" -f $(if ($Daily) { '_daily' } else { '' }), (Get-Date))
function Write-Log($m) { "$((Get-Date).ToString('yyyy-MM-dd HH:mm:ss')) $m" | Add-Content -Path $log -Encoding UTF8 }

try {
    # 대기는 횟수가 아니라 시각으로 끊는다 — Get-ScheduledTask 가 바쁜 시간대엔 한 번에 수 초씩 걸려
    # '10초×N회'가 실제로는 몇 배가 됐다(2026-12-04: 10분 예정 대기가 25분+).
    $deadline = (Get-Date).AddMinutes(20)
    for ($i = 0; (Get-Date) -lt $deadline; $i++) {
        $t = Get-ScheduledTask -TaskName '차트데이터_1620_수집' -ErrorAction SilentlyContinue
        if (-not $t -or $t.State -ne 'Running') { break }
        if ($i -eq 0) { Write-Log 'waiting for chart-data task...' }
        Start-Sleep -Seconds 10
    }

    Write-Log 'weekly start'
    $pyArgs = if ($Daily) { @('--daily', '--publish') } else { @('--send', '--publish', '--to', 'dm') }
    if ($Force -and -not $Daily) { $pyArgs += '--force'; Write-Log 'force: 주간 마감 확인 건너뜀(휴장 주 수동 실행)' }
    & $py -X utf8 -u (Join-Path $proj 'sperandeo\weekly.py') @pyArgs 2>&1 | Add-Content -Path $log -Encoding UTF8
    if ($LASTEXITCODE -ne 0) { Write-Log "ERROR: weekly exit $LASTEXITCODE"; exit 1 }

    # 같은 시간대 git 자동화가 돌고 있으면 끝날 때까지 대기(최대 10분)
    $deadline = (Get-Date).AddMinutes(10)
    for ($i = 0; (Get-Date) -lt $deadline; $i++) {
        $busy = $false
        foreach ($tn in @('시장건전성_1635_수집', 'QuantDataWeekly', '수급동향_1540_수집', '주도섹터_필터링_매일1530', '투자전략_1730_수집', '시장레버리지_1730_수집')) {
            $t = Get-ScheduledTask -TaskName $tn -ErrorAction SilentlyContinue
            if ($t -and $t.State -eq 'Running') { $busy = $true }
        }
        if (-not $busy) { break }
        if ($i -eq 0) { Write-Log 'waiting for other git tasks to finish...' }
        Start-Sleep -Seconds 10
    }
    Write-Log 'git step start'

    # 게시 파일 두 개만 올린다(add -A·add docs 금지: 다른 작업의 미완성 변경이 섞이지 않게)
    git add -- docs/sperandeo.html docs/sperandeo_data.js 2>&1 | Add-Content -Path $log -Encoding UTF8
    git diff --staged --quiet -- docs/sperandeo.html docs/sperandeo_data.js
    if ($LASTEXITCODE -ne 0) {
        git commit -m ("sperandeo: {0:yyyy-MM-dd} {1} 전환 후보 갱신" -f (Get-Date), $(if ($Daily) { '일일' } else { '주간' })) -- docs/sperandeo.html docs/sperandeo_data.js 2>&1 | Add-Content -Path $log -Encoding UTF8
    }
    # 로컬에만 있는 커밋(이번 것 또는 앞 회차에서 푸시 실패한 것)이 있으면 올린다
    git fetch origin main 2>&1 | Add-Content -Path $log -Encoding UTF8
    $ahead = (git rev-list --count origin/main..HEAD -- docs/sperandeo.html docs/sperandeo_data.js 2>$null)
    if ([int]$ahead -gt 0) {
        git pull --rebase --autostash -X theirs origin main 2>&1 | Add-Content -Path $log -Encoding UTF8
        if ($LASTEXITCODE -ne 0) {
            if (Test-Path (Join-Path $proj '.git/rebase-merge')) {
                git checkout --theirs -- . 2>&1 | Add-Content -Path $log -Encoding UTF8
                git add -u 2>&1 | Add-Content -Path $log -Encoding UTF8
                git -c core.editor=true rebase --continue 2>&1 | Add-Content -Path $log -Encoding UTF8
            }
            else {
                Write-Log 'ERROR: pull --rebase failed before rebase started - manual check needed'
                exit 1
            }
        }
        git push origin main 2>&1 | Add-Content -Path $log -Encoding UTF8
        if ($LASTEXITCODE -ne 0) { Write-Log 'ERROR: git push failed'; exit 1 }
        Write-Log 'OK: pushed sperandeo page'
    }
    else {
        Write-Log 'OK: nothing to push'
    }
    exit 0
}
catch {
    Write-Log "ERROR: $($_.Exception.Message)"
    exit 1
}

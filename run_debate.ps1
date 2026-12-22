# =====================================================================
# AI 토론 게시 (Claude 예약 작업 ai-debate-daily 가 호출, 2026-12-22)
#  - 예약 작업이 ai-debate\debates\YYYY-MM-DD.json(대본)을 쓴 뒤 이 스크립트를 부른다:
#    ai-debate\publish.py 가 숫자 검증 → docs\data\debate\날짜.json → 뉴스 브리핑 페이지
#    ('💬 토론' 탭)·알파노트 홈 재생성 → 커밋·푸시(=배포). 텔레그램 발송은 없다.
#  - 검증에 실패하면 아무것도 쓰지 않고 끝난다(사이트에는 직전 토론이 그대로 남는다).
#  - git 패턴은 run_gaze.ps1 과 동일 (브랜치 가드, autostash 리베이스). add 는 docs 와 대본 폴더만.
#  - 종료 코드: 0 정상 / 2 페이지는 만들었으나 게시(푸시) 실패 / 1 검증 실패·오류.
#  - 사용: run_debate.ps1 [-Day 2026-12-22]   (생략하면 오늘)
# =====================================================================
param([string]$Day = (Get-Date).ToString('yyyy-MM-dd'))
$proj = $PSScriptRoot
Set-Location $proj

# --- 브랜치 가드: 자동화는 항상 main 기준 (-f 금지 — run_market.ps1 주석 참조) ---
if (Test-Path (Join-Path $proj '.git/rebase-merge')) { git rebase --quit 2>$null }
$branch = (git rev-parse --abbrev-ref HEAD 2>$null)
if ($branch -ne 'main') {
    git checkout main 2>$null | Out-Null
    if ((git rev-parse --abbrev-ref HEAD 2>$null) -ne 'main') {
        "$((Get-Date).ToString('yyyy-MM-dd HH:mm:ss')) [debate] branch '$branch' -> main FAILED (uncommitted edits in the way?) - abort, nothing discarded" |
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
$log = Join-Path $logDir ("debate_{0:yyyyMMdd_HHmmss}.log" -f (Get-Date))
function Write-Log($m) { "$((Get-Date).ToString('yyyy-MM-dd HH:mm:ss')) $m" | Add-Content -Path $log -Encoding UTF8; Write-Host $m }

$published = $true
try {
    # 대본 검증 → 공개 데이터 → 뉴스 브리핑 페이지('💬 토론' 탭) + 알파노트 홈 재생성
    & $py -X utf8 -u (Join-Path $proj 'ai-debate\publish.py') $Day 2>&1 | Tee-Object -Variable pubOut | Add-Content -Path $log -Encoding UTF8
    $pubCode = $LASTEXITCODE
    $pubOut | Where-Object { $_ -match '검증|공개 데이터|말풍선|조사 메모|  - ' } | ForEach-Object { Write-Host $_ }
    if ($pubCode -ne 0) { Write-Log "ERROR: publish.py exit $pubCode (검증 실패면 대본을 고쳐 다시 실행)"; exit 1 }

    if ($published) {
        git add docs ai-debate/debates 2>&1 | Add-Content -Path $log -Encoding UTF8
        git diff --staged --quiet
        if ($LASTEXITCODE -ne 0) {
            git commit -m "debate: $Day AI 토론 게시" 2>&1 | Add-Content -Path $log -Encoding UTF8
            git pull --rebase --autostash -X theirs origin main 2>&1 | Add-Content -Path $log -Encoding UTF8
            if ($LASTEXITCODE -ne 0) {
                if (Test-Path (Join-Path $proj '.git/rebase-merge')) {
                    # 생성물 충돌만 로컬 본 채택(add -A 금지 — run_market.ps1 주석 참조)
                    git checkout --theirs -- . 2>&1 | Add-Content -Path $log -Encoding UTF8
                    git add -u 2>&1 | Add-Content -Path $log -Encoding UTF8
                    git -c core.editor=true rebase --continue 2>&1 | Add-Content -Path $log -Encoding UTF8
                }
                else {
                    Write-Log 'ERROR: pull --rebase failed before rebase started - manual check needed'
                    $published = $false
                }
            }
            if ($published) {
                git push origin main 2>&1 | Add-Content -Path $log -Encoding UTF8
                if ($LASTEXITCODE -ne 0) { Write-Log 'ERROR: git push failed'; $published = $false }
                else { Write-Log 'OK: pushed debate' }
            }
        }
        else {
            Write-Log 'OK: no change, nothing to push'
        }
    }

    if ($published) { exit 0 } else { exit 2 }
}
catch {
    Write-Log "ERROR: $($_.Exception.Message)"
    exit 1
}

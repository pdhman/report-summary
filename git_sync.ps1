# =====================================================================
# 내려받기(pull --rebase) → 올리기(push) 를 겹침에 강하게. 예약 작업 래퍼에서 dot-source 해서 쓴다.
#   . (Join-Path $PSScriptRoot 'git_sync.ps1');  if (-not (Sync-Push -Log $log -ResolveDocs)) { exit 1 }
#  - 2026-12-24: RS 갱신이 12/21·23·24 연속 'cannot lock ref refs/remotes/origin/main' 로 실패.
#    커밋 직후 다른 프로그램의 자동 fetch 가 같은 순간에 원격 기록을 갱신해서 생긴다. 커밋에 붙어 일어나
#    실행 시각을 옮겨도 소용없고, 잠깐 뒤 다시 하면 풀린다.
#  - 강제 푸시·강제 체크아웃은 하지 않는다. 커밋은 부르는 쪽이 먼저 해 둔다.
#  - UTF-8 BOM 으로 저장할 것(작업 스케줄러의 PowerShell 5.1).
# =====================================================================
function Sync-Push {
    param([Parameter(Mandatory)][string]$Log, [switch]$ResolveDocs, [switch]$Autostash, [int]$MaxTries = 4, [int]$WaitSec = 10)
    function SLog($m) { "$((Get-Date).ToString('yyyy-MM-dd HH:mm:ss')) $m" | Add-Content -Path $Log -Encoding UTF8 }
    $rebaseDir = Join-Path (git rev-parse --absolute-git-dir) 'rebase-merge'
    $pullArgs = @('pull', '--rebase', '-X', 'theirs', 'origin', 'main')
    if ($Autostash) { $pullArgs = @('pull', '--rebase', '--autostash', '-X', 'theirs', 'origin', 'main') }

    for ($n = 1; $n -le $MaxTries; $n++) {
        $step = 'pull'
        git @pullArgs 2>&1 | Add-Content -Path $Log -Encoding UTF8
        $ok = ($LASTEXITCODE -eq 0)
        if (-not $ok -and (Test-Path $rebaseDir)) {
            # 진짜 내용 충돌: 다시 해도 똑같으므로 재시도하지 않는다
            if (-not $ResolveDocs) { SLog 'ERROR: rebase conflict - manual check needed'; return $false }
            git checkout --theirs -- docs 2>&1 | Add-Content -Path $Log -Encoding UTF8
            git add -u docs 2>&1 | Add-Content -Path $Log -Encoding UTF8
            git -c core.editor=true rebase --continue 2>&1 | Add-Content -Path $Log -Encoding UTF8
            if (Test-Path $rebaseDir) { SLog 'ERROR: rebase conflict not resolved - manual check needed'; return $false }
            $ok = $true
        }
        if ($ok) {
            $step = 'push'
            git push origin main 2>&1 | Add-Content -Path $Log -Encoding UTF8
            if ($LASTEXITCODE -eq 0) { if ($n -gt 1) { SLog "OK: succeeded on try $n" }; return $true }
        }
        if ($n -lt $MaxTries) {
            SLog "WARN: git $step failed (try $n/$MaxTries) - retry in $($WaitSec * $n)s"
            Start-Sleep -Seconds ($WaitSec * $n)
        }
    }
    SLog "ERROR: git $step failed after $MaxTries tries"
    return $false
}

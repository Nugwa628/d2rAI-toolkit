# Tests tools\ci_toolkit_pin.ps1 inside a throwaway repository (own bare origin and clone as the runner's checkout).
# It never touches the toolkit's own worktrees or a real runner cache.
#   powershell -ExecutionPolicy Bypass -File tests\tools\ci_toolkit_pin_test.ps1
$ErrorActionPreference = 'Stop'
$script = Join-Path (Split-Path (Split-Path $PSScriptRoot -Parent) -Parent) 'tools\ci_toolkit_pin.ps1'
$scratch = Join-Path ([IO.Path]::GetTempPath()) ("ctp-test-" + [guid]::NewGuid().ToString('N').Substring(0, 8))
New-Item -ItemType Directory $scratch | Out-Null
function G { $ErrorActionPreference = 'Continue'; & git -c user.name=t -c user.email=t@example.invalid @args 2>&1 | Out-Null }
$origin = Join-Path $scratch 'origin.git'; $main = Join-Path $scratch 'main'; $other = Join-Path $scratch 'other'
$base = Join-Path $scratch 'wt'; $pin = Join-Path $scratch 'toolkit.version'
G init -q --bare -b main $origin
G clone -q $origin $other
New-Item -ItemType Directory (Join-Path $other 'modkit') | Out-Null
Set-Content (Join-Path $other 'modkit\__init__.py') ''
G -C $other add -A
G -C $other commit -q -m base
G -C $other push -q origin HEAD:main
$first = (& git -C $other rev-parse HEAD).Trim()
G clone -q $origin $main
New-Item -ItemType Directory (Join-Path $main 'build\CascLib\Release') -Force | Out-Null
Set-Content (Join-Path $main 'build\CascLib\Release\CascLib.dll') ''
$fail = 0
function Check([string]$name, [bool]$ok) { if ($ok) { Write-Host "PASS $name" } else { Write-Host "FAIL $name"; $script:fail++ } }
function Run {
    $ErrorActionPreference = 'Continue'
    # -Command, not -File: Windows PowerShell drops an empty '' argument passed to a native exe
    $out = & powershell -NoProfile -ExecutionPolicy Bypass -Command "& '$script' -Main '$main' -PinFile '$pin' -Base '$base' -Submodule ''" 2>&1 | Out-String
    [pscustomobject]@{ Code = $LASTEXITCODE; Out = $out }
}

try {
    # Missing and invalid pins
    $r = Run; Check 'missing pin file fails' ($r.Code -ne 0 -and $r.Out -match 'is missing')
    Set-Content $pin "# comment only"
    $r = Run; Check 'pin with no SHA line fails' ($r.Code -ne 0 -and $r.Out -match 'must be a commit SHA')
    Set-Content $pin "main"
    $r = Run; Check 'branch name pin fails' ($r.Code -ne 0 -and $r.Out -match 'must be a commit SHA')
    Set-Content $pin "deadbeefdeadbeefdeadbeefdeadbeefdeadbeef"
    $r = Run; Check 'unknown commit fails' ($r.Code -ne 0 -and $r.Out -match 'is not in')

    # Valid pin: comment and blank lines skipped, short SHA, BOM; resolves to a detached worktree and writes GITHUB_ENV
    [IO.File]::WriteAllText($pin, "# toolkit pin`r`n`r`n  $($first.Substring(0, 12))  `r`n", [Text.UTF8Encoding]::new($true))
    $envFile = Join-Path $scratch 'github_env'; $env:GITHUB_ENV = $envFile
    $r = Run
    $dir = Join-Path $base $first
    Check 'valid pin makes worktree' ($r.Code -eq 0 -and $r.Out -match "toolkit $first at" -and (Test-Path (Join-Path $dir 'modkit')))
    Check 'worktree is at the pinned commit' ((& git -C $dir rev-parse HEAD).Trim() -eq $first)
    $envText = Get-Content -Raw $envFile
    Check 'GITHUB_ENV points at the worktree' ($envText -match [regex]::Escape("D2R_TOOLKIT=$dir") -and $envText -match 'D2R_TOOLKIT_STRICT=1' -and $envText -match 'MODKIT_CASCLIB=')
    Remove-Item Env:GITHUB_ENV
    Check 'shared checkout not moved' ((& git -C $main rev-parse HEAD).Trim() -eq $first -and (& git -C $main status --porcelain --untracked-files=no) -eq $null)

    # Existing worktree reused; half-made one repaired
    $r = Run; Check 'second run reuses worktree' ($r.Code -eq 0 -and $r.Out -match "toolkit $first at")
    Remove-Item -Recurse -Force (Join-Path $dir 'modkit')
    $r = Run; Check 'half-made worktree remade' ($r.Code -eq 0 -and (Test-Path (Join-Path $dir 'modkit\__init__.py')))
    Remove-Item -Recurse -Force $dir
    $r = Run; Check 'deleted worktree folder remade' ($r.Code -eq 0 -and (Test-Path (Join-Path $dir 'modkit')))

    # A pin newer than the shared checkout is fetched; the checkout's branch stays put
    G -C $other commit -q --allow-empty -m next
    G -C $other push -q origin HEAD:main
    $second = (& git -C $other rev-parse HEAD).Trim()
    Set-Content $pin $second
    $r = Run
    Check 'new pin fetched into own worktree' ($r.Code -eq 0 -and (& git -C (Join-Path $base $second) rev-parse HEAD).Trim() -eq $second)
    Check 'fetch did not move shared checkout' ((& git -C $main rev-parse HEAD).Trim() -eq $first)

    # D2R_TOOLKIT and PYTHONPATH are exactly <Base>\<full sha>: a mod keeps its paths by passing its cache as -Base
    $env:GITHUB_ENV = $envFile; Remove-Item $envFile
    $r = Run
    $lines = Get-Content $envFile; Remove-Item Env:GITHUB_ENV
    $want = Join-Path $base $second
    Check 'exports are exactly Base\sha' ($r.Code -eq 0 -and $lines -contains "D2R_TOOLKIT=$want" -and $lines -contains "PYTHONPATH=$want")

    # -MutexName: a job waits while another holder (an older copy of this logic) has the same lock, then runs
    $lock = 'Global\ctp-test-' + [guid]::NewGuid().ToString('N')
    $held = [System.Threading.Mutex]::new($true, $lock)
    $out = Join-Path $scratch 'locked.txt'
    $p = Start-Process powershell -PassThru -WindowStyle Hidden -RedirectStandardOutput $out -ArgumentList @(
        '-NoProfile', '-ExecutionPolicy', 'Bypass', '-Command',
        "& '$script' -Main '$main' -PinFile '$pin' -Base '$base' -Submodule '' -MutexName '$lock'")
    $null = $p.Handle  # cache the handle, or ExitCode reads null after exit
    $waited = -not $p.WaitForExit(8000)
    $held.ReleaseMutex(); $held.Dispose()
    $done = $p.WaitForExit(60000)
    Check '-MutexName waits for the holder, then runs' ($waited -and $done -and $p.ExitCode -eq 0 -and (Get-Content -Raw $out) -match "toolkit $second at")
    if (-not $done -or $p.ExitCode -ne 0) { Write-Host "waited=$waited done=$done code=$($p.ExitCode)"; Get-Content $out }

    # Missing CascLib in the shared checkout fails after resolving
    Remove-Item (Join-Path $main 'build\CascLib\Release\CascLib.dll')
    $r = Run; Check 'missing CascLib fails' ($r.Code -ne 0 -and $r.Out -match 'CascLib is missing')
} finally {
    Remove-Item -Recurse -Force $scratch -ErrorAction SilentlyContinue
}
if ($fail) { Write-Host "$fail failed"; exit 1 }
Write-Host 'all passed'

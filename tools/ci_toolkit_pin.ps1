# CI: puts the toolkit commit a mod's pin file (toolkit.version) names in its own worktree on the runner and points the
# rest of the job at it (D2R_TOOLKIT, PYTHONPATH, D2R_TOOLKIT_STRICT, MODKIT_CASCLIB in GITHUB_ENV). The runner's shared
# toolkit checkout (-Main) is only fetched, never moved, so a pull or a checked-out branch there cannot change a job.
#   powershell -ExecutionPolicy Bypass -File <toolkit>\tools\ci_toolkit_pin.ps1 -Main <runner checkout> [-PinFile toolkit.version] [-Base <dir>] [-MutexName <lock>]
# -PinFile: first non-comment line is a 7-40 hex commit SHA. -Base (the worktrees' parent) defaults to the runner's tool
# cache. -MutexName is the machine-wide lock: a mod replacing its own copy of this logic passes that copy's -Base and lock
# name, so paths stay the same and old and new jobs on one runner still take turns. -Submodule '' skips the submodule
# update. Prints "toolkit <sha> at <dir>"; exits non-zero on any failure.
param([Parameter(Mandatory)] [string]$Main, [string]$PinFile = 'toolkit.version', [string]$Base,
      [string]$Submodule = 'third_party/PluginSDK', [string]$MutexName = 'Global\d2r-ci-toolkit')
$ErrorActionPreference = 'Continue'  # native stderr is progress here; every git call's exit code is checked
if (-not $Base) {
    if (-not $env:RUNNER_TOOL_CACHE) { throw "pass -Base or set RUNNER_TOOL_CACHE" }
    $Base = Join-Path $env:RUNNER_TOOL_CACHE "d2r-toolkit"
}
if (-not (Test-Path -LiteralPath $PinFile -PathType Leaf)) { throw "pin file $PinFile is missing" }
$pin = @(Get-Content -LiteralPath $PinFile | ForEach-Object { "$_".Trim().TrimStart([char]0xFEFF) } | Where-Object { $_ -and -not $_.StartsWith('#') })[0]
if ($pin -notmatch '^[0-9a-fA-F]{7,40}$') { throw "${PinFile}: the first non-comment line must be a commit SHA" }
# A runner's jobs run at once on one machine: one at a time may fetch in the shared checkout and make the worktree.
$mutex = [System.Threading.Mutex]::new($false, $MutexName)
try {
    # a job killed while holding the mutex abandons it: the next waiter gets it with this exception
    try { [void]$mutex.WaitOne() } catch [System.Threading.AbandonedMutexException] {}
    git -C $Main cat-file -e "$pin^{commit}" 2>$null
    if ($LASTEXITCODE -ne 0) {
        git -C $Main fetch -q origin
        if ($LASTEXITCODE -ne 0) { throw "git fetch in $Main failed ($LASTEXITCODE)" }
    }
    $sha = "$(git -C $Main rev-parse --verify -q "$pin^{commit}")".Trim()
    if ($LASTEXITCODE -ne 0 -or $sha -notmatch '^[0-9a-f]{40}$') { throw "toolkit commit $pin is not in $Main (pushed to origin?)" }
    $dir = Join-Path $Base $sha
    if (-not (Test-Path (Join-Path $dir "modkit"))) {
        # a half-made worktree (a cancelled job) or a folder deleted by hand: drop its registration and folder, then add it again
        if (Test-Path $dir) { git -C $Main worktree remove --force $dir 2>$null }
        if (Test-Path $dir) { Remove-Item -Recurse -Force $dir }
        git -C $Main worktree prune  # forgets worktrees whose folder is gone, which `worktree add` would refuse
        git -C $Main worktree add -q --detach $dir $sha
        if ($LASTEXITCODE -ne 0) { throw "git worktree add $dir failed ($LASTEXITCODE)" }
    }
    if ($Submodule) {
        git -C $dir submodule update --init $Submodule
        if ($LASTEXITCODE -ne 0) { throw "submodule update $Submodule in $dir failed ($LASTEXITCODE)" }
    }
} finally {
    $mutex.ReleaseMutex()
}
# build/ is untracked: only the shared checkout has the CascLib that modkit loads
$casc = Join-Path $Main "build\CascLib\Release\CascLib.dll"
if (-not (Test-Path $casc)) { throw "CascLib is missing in $Main ($casc): run build_casclib.ps1 there" }
Write-Output "toolkit $sha at $dir"
if ($env:GITHUB_ENV) {
    Add-Content -Encoding utf8 $env:GITHUB_ENV "D2R_TOOLKIT=$dir"
    Add-Content -Encoding utf8 $env:GITHUB_ENV "PYTHONPATH=$dir"
    Add-Content -Encoding utf8 $env:GITHUB_ENV "D2R_TOOLKIT_STRICT=1"
    Add-Content -Encoding utf8 $env:GITHUB_ENV "MODKIT_CASCLIB=$casc"
}

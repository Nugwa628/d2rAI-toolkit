# Job-started hook for a mod's self-hosted runners. A fork PR's workflow comes from the PR, so it can rewrite runs-on to
# reach the runner; this hook lives on the runner machine, outside any checkout, and fails the job before a single step
# of it runs unless the run is trusted:
#   - the repository is in the allowed list, and
#   - the event is push or workflow_dispatch (only users with write access can start them), or a pull_request whose head
#     branch is in the same repository. Every other event (pull_request_target, workflow_run, issue_comment, ...) and any
#     missing or unreadable event payload or allowed list fails closed.
# The allowed list is -Repos, else ci_runner_guard.repos beside this script (one owner/name per line, # comments). The
# runner starts the hook with no arguments, so the file is the usual config.
# Install (runner owner only): copy this file and a ci_runner_guard.repos to a folder outside every runner work dir that
# the runner service account can read but not write, set ACTIONS_RUNNER_HOOK_JOB_STARTED=<that folder>\ci_runner_guard.ps1
# in each runner's .env and restart the runner. Docs: docs/toolkit-finder.md.
param([string[]]$Repos)
$ErrorActionPreference = 'Stop'

function Deny-Run([string]$why) {
    Write-Output "::error::runner guard: $why. This runner only builds trusted runs of $($Repos -join ', ')."
    exit 1
}

if (-not $Repos) {
    try {
        $Repos = @(Get-Content -Encoding UTF8 -LiteralPath (Join-Path $PSScriptRoot 'ci_runner_guard.repos') |
            ForEach-Object { ($_ -replace '#.*', '').Trim() } | Where-Object { $_ })
    } catch { $Repos = @() }
}
if (-not $Repos) { Deny-Run 'no allowed repositories configured' }

$repo = $env:GITHUB_REPOSITORY
$eventName = $env:GITHUB_EVENT_NAME
if (-not $repo -or $Repos -notcontains $repo) { Deny-Run "repository '$repo' is not allowed" }
if ($eventName -in 'push', 'workflow_dispatch') { exit 0 }
if ($eventName -ne 'pull_request') { Deny-Run "event '$eventName' is not allowed" }
try { $payload = Get-Content -Raw -Encoding UTF8 -LiteralPath $env:GITHUB_EVENT_PATH | ConvertFrom-Json } catch { Deny-Run 'no readable event payload' }
$head = $payload.pull_request.head.repo.full_name
# a plain owner/name string only: -ne against an array filters it instead of comparing, which could let a run through
if ($head -isnot [string] -or $head -notmatch '^[^/\s]+/[^/\s]+$' -or $head -ne $repo) { Deny-Run "pull request from '$head' (a fork)" }
exit 0

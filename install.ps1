# Install smolcoder on Windows. Read it first if you like: it's short, and it asks before any change.
#
#   powershell -ExecutionPolicy ByPass -c "irm https://github.com/wchawkins/smolcoder/releases/latest/download/install.ps1 | iex"
#
# What it does:
#   1. Finds uv (https://docs.astral.sh/uv), the Python package manager smolcoder installs with.
#      If uv is missing, it shows Astral's official installer and runs it only if you say yes.
#   2. uv tool install smolcoder: an isolated environment, with Python downloaded by uv if needed.
#   3. Puts uv's tool folder on your PATH (uv tool update-shell) if it isn't already.
#   4. Offers to run `smolcoder setup`, which checks for Ollama and a model (and asks before changing anything).
#
# Settings (for testing, or to install something other than the latest release):
#   $env:SMOLCODER_PACKAGE          what to install (default: smolcoder), e.g. a path to a wheel
#   $env:SMOLCODER_NO_MODIFY_PATH=1 skip step 3
#
# smolcoder's commands run best in Git Bash: install Git for Windows (https://git-scm.com/download/win) too.

& {
    $ErrorActionPreference = "Stop"
    $package = if ($env:SMOLCODER_PACKAGE) { $env:SMOLCODER_PACKAGE } else { "smolcoder" }
    $uvInstaller = "https://astral.sh/uv/install.ps1"
    # With no one to answer (CI, redirected input), every answer is the default.
    $interactive = [Environment]::UserInteractive -and -not [Console]::IsInputRedirected

    function Ask([string]$question, [bool]$default) {
        if (-not $interactive) { return $default }
        $hint = if ($default) { "[Y/n]" } else { "[y/N]" }
        $answer = (Read-Host "$question $hint").Trim().ToLower()
        if ($answer -eq "") { return $default }
        return $answer -in @("y", "yes")
    }

    function Find-Uv {
        $cmd = Get-Command uv -ErrorAction SilentlyContinue
        if ($cmd) { return $cmd.Source }
        # Where Astral's installer puts it; not on PATH until a new terminal starts.
        foreach ($candidate in @("$HOME\.local\bin\uv.exe", "$HOME\.cargo\bin\uv.exe")) {
            if (Test-Path $candidate) { return $candidate }
        }
        return $null
    }

    $uv = Find-Uv
    if (-not $uv) {
        Write-Host "smolcoder installs with uv, Astral's Python package manager (https://docs.astral.sh/uv)."
        Write-Host "uv isn't installed. Astral's official installer is:"
        Write-Host "    powershell -ExecutionPolicy ByPass -c `"irm $uvInstaller | iex`""
        if (-not (Ask "Run it now?" $false)) {
            Write-Host "Nothing was changed. Install uv yourself and run this again, or use pipx: pipx install smolcoder"
            return
        }
        powershell -ExecutionPolicy ByPass -c "irm $uvInstaller | iex"
        $uv = Find-Uv
        if (-not $uv) {
            Write-Host "uv was installed, but this script can't find it. Open a new terminal and run this again."
            return
        }
    }

    Write-Host "Installing smolcoder with $uv"
    & $uv tool install --upgrade $package
    if ($LASTEXITCODE -ne 0) { throw "uv tool install failed (exit $LASTEXITCODE)" }

    $binDir = (& $uv tool dir --bin).Trim()
    $smolcoder = Join-Path $binDir "smolcoder.exe"
    $onPath = ($env:PATH -split ";") | Where-Object { $_.TrimEnd("\") -ieq $binDir.TrimEnd("\") }
    if (-not $onPath) {
        if ($env:SMOLCODER_NO_MODIFY_PATH -eq "1") {
            Write-Host "Add $binDir to your PATH to run smolcoder by name."
        } else {
            & $uv tool update-shell
            Write-Host "Open a new terminal to run smolcoder by name."
        }
    }

    & $smolcoder --version
    if ($LASTEXITCODE -ne 0) { throw "smolcoder didn't start (exit $LASTEXITCODE)" }
    if (Ask "Run smolcoder setup now (checks for Ollama and a model, and asks before each change)?" $true) {
        if ($interactive) { & $smolcoder setup } else { & $smolcoder setup --check }
    } else {
        Write-Host "Next: run smolcoder setup"
    }
}

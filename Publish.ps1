$ErrorActionPreference='Stop'
Set-Location -LiteralPath $PSScriptRoot
function Check($msg) { if ($LASTEXITCODE -ne 0) { throw $msg } }
try {
  if (-not (Get-Command git.exe -ErrorAction SilentlyContinue) -or -not (Get-Command gh.exe -ErrorAction SilentlyContinue)) { throw 'Install Git for Windows and GitHub CLI (winget install Git.Git; winget install GitHub.cli), then reopen.' }
  gh auth status
  if ($LASTEXITCODE -ne 0) {
    gh auth login --hostname github.com --git-protocol https --web --scopes workflow
    Check 'GitHub sign-in did not complete.'
  }
  $owner=gh api user --jq .login
  Check 'Could not identify GitHub account.'
  $repo='akkaaassh/photobridge'
  if($owner -ine 'akkaaassh'){throw "Sign in as akkaaassh to publish to $repo."}
  $remote=gh repo view $repo --json isEmpty,visibility,nameWithOwner | ConvertFrom-Json
  Check 'Repository could not be accessed'
  if($remote.visibility -ne 'PUBLIC'){throw 'Expected the public repository.'}
  if(-not $remote.isEmpty){throw 'Repository already has source. Do not overwrite it. See RELEASES.md for updating existing source.'}
  Write-Host "This will publish ONLY PhotoBridge source code to https://github.com/$repo (public). Its main branch workflow will build the installer."
  if ((Read-Host "Type PUBLISH to continue") -ne 'PUBLISH') { throw 'Canceled' }
  if (Test-Path .git) { throw 'This folder is already a Git repository. Use the existing repository release procedure.' }
  git init -b main
  Check 'Git init failed'
  # Explicit source allowlist. Never stage archive, database, credentials or Android release key.
  git add -- .gitignore .github ui assets tests app.py core.py gateway.py updater.py android ui_render.py release_config.json requirements-build.txt Install.ps1 'Install PhotoBridge.cmd' apply_update.ps1 installer Publish.ps1 'Publish to GitHub.cmd' README.md RELEASES.md SHORTCUTS.md
  Check 'Source staging failed'
  git -c user.name="$owner" -c user.email="$owner@users.noreply.github.com" commit -m "PhotoBridge Windows build-release updater"
  Check 'Initial commit failed'
  gh auth setup-git --hostname github.com
  Check 'GitHub credential setup failed'
  git remote add origin "https://github.com/$repo.git"
  Check 'Could not add GitHub remote'
  git push -u origin main
  Check 'Source push failed; see RELEASES.md for retry steps.'
  Write-Host "Actions: https://github.com/$repo/actions" -ForegroundColor Green
  Write-Host "Releases: https://github.com/$repo/releases/latest"
} catch { Write-Host $_.Exception.Message -ForegroundColor Red; exit 1 }

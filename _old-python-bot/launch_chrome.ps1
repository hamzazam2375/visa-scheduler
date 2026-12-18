# Starts Chrome so the bot can attach to it.
# After it opens: log in yourself, solve any CAPTCHA, go to the schedule page,
# then run:  python bot.py
#
# Second browser:  .\launch_chrome.ps1 -Config config2.yaml
#   then run:      python bot.py --config config2.yaml
#
# It uses its own profile folder (chrome_profile in the config) because Chrome
# does not allow remote control of your everyday profile. Your login is
# remembered in that folder between runs.

param([string]$Config = "config.yaml")

$ErrorActionPreference = "Stop"

# Port, profile folder and proxy all come from the config file
$configText = Get-Content (Join-Path $PSScriptRoot $Config) -Raw

function Get-ConfigValue([string]$key, [string]$default) {
    $pattern = '(?m)^' + $key + ':\s*"?([^"\r\n#]*)"?'
    if ($configText -match $pattern) {
        $v = $Matches[1].Trim()
        if ($v) { return $v }
    }
    return $default
}

$port = if ($configText -match '(?m)^cdp_url:.*:(\d+)') { $Matches[1] } else { "9222" }

$candidates = @(
    "$env:ProgramFiles\Google\Chrome\Application\chrome.exe",
    "${env:ProgramFiles(x86)}\Google\Chrome\Application\chrome.exe",
    "$env:LOCALAPPDATA\Google\Chrome\Application\chrome.exe"
)
$chrome = $candidates | Where-Object { Test-Path $_ } | Select-Object -First 1
if (-not $chrome) {
    Write-Error "Google Chrome was not found. Edit launch_chrome.ps1 and set the path manually."
}

$profileDir = Join-Path $PSScriptRoot (Get-ConfigValue "chrome_profile" "chrome-profile")
$proxyHost = Get-ConfigValue "proxy_host" ""
$proxyPort = Get-ConfigValue "proxy_port" "0"

$chromeArgs = @(
    "--remote-debugging-port=$port",
    "--user-data-dir=`"$profileDir`"",
    "--no-first-run",
    "--no-default-browser-check"
)
if ($proxyHost) {
    $chromeArgs += "--proxy-server=http://${proxyHost}:${proxyPort}"
}

Start-Process -FilePath $chrome -ArgumentList $chromeArgs

$proxyText = if ($proxyHost) { "${proxyHost}:${proxyPort}" } else { "none" }
Write-Host "Chrome started (port $port, profile $profileDir, proxy $proxyText)."
Write-Host "Log in, open the schedule page, then run: python bot.py --config $Config"

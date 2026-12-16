param(
    [Parameter(Mandatory)][string]$LocalRoot,
    [Parameter(Mandatory)][string]$DeepWikiRoot,
    [ValidateSet('up','stop','ps','check','build')][string]$Action = 'ps',
    [ValidateSet('both','stella','deep')][string]$Project = 'both',
    [switch]$Compare
)
$ErrorActionPreference = 'Stop'
function Invoke-DockerChecked {
    & docker @args
    if ($LASTEXITCODE) { throw "Docker exit $LASTEXITCODE" }
}
$LocalRoot = (Resolve-Path $LocalRoot).Path
$DeepWikiRoot = (Resolve-Path $DeepWikiRoot).Path
$repo = (Resolve-Path "$PSScriptRoot/../..").Path
if ($Action -eq 'build') {
    if ($Project -ne 'deep') {
        Invoke-DockerChecked build --platform linux/amd64 -t stellawiki/stellawiki-api:local-p0 -t stellawiki/stellawiki-worker:local-p0 "$repo/backend"
        Invoke-DockerChecked build --platform linux/amd64 -t stellawiki/stellawiki-web:local-p0 "$repo/web"
    }
    if ($Project -ne 'stella') {
        foreach ($part in 'Web','Api') {
            Invoke-DockerChecked build -t "deepwiki-open-$($part.ToLower()):local-p0" -f "$PSScriptRoot/Deep$part.Dockerfile" $DeepWikiRoot
        }
    }
    return
}
$settings = @{
    ADAL_DIR = "$env:APPDATA/adalflow".Replace('\','/')
    CACHE_DIR = "$env:APPDATA/adalflow/wikicache".Replace('\','/')
}
$projects = @{}
if ($Project -ne 'stella') {
    $key = Get-Content -LiteralPath "$DeepWikiRoot/.env" | Where-Object { $_ -match '^\s*GOOGLE_API_KEY\s*=' } | Select-Object -Last 1
    $settings.GOOGLE_API_KEY = ($key -split '=',2)[1].Trim().Trim('"',"'")
    $projects.deep = @('-f',"$PSScriptRoot/deepwiki.yaml")
}
if ($Project -ne 'deep') {
    $required = 'CHAT_BASE_URL','CHAT_API_KEY','CHAT_MODEL','CHAT_STREAM_INCLUDE_USAGE',
        'EMBEDDING_BASE_URL','EMBEDDING_API_KEY','EMBEDDING_MODEL','EMBEDDING_DIMENSIONS',
        'EMBEDDING_BATCH_SIZE','POSTGRES_DB'
    foreach ($line in Get-Content -LiteralPath "$LocalRoot/models.env" -Encoding UTF8) {
        if ($line -match '^\s*(#|$)') { continue }
        $name,$value = $line -split '=',2
        if ($name -cnotin ($required + 'CHAT_PROTOCOL') -or $settings.ContainsKey("STELLA_$name") -or [string]::IsNullOrWhiteSpace($value)) {
            throw 'Invalid, duplicate or empty models.env entry'
        }
        $settings["STELLA_$name"] = $value.Trim()
    }
    if (!$settings.ContainsKey('STELLA_CHAT_PROTOCOL')) { $settings.STELLA_CHAT_PROTOCOL = 'chat_completions' }
    if ($settings.STELLA_CHAT_PROTOCOL -notin 'chat_completions','responses') { throw 'Invalid CHAT_PROTOCOL' }
    foreach ($name in $required) {
        if (!$settings.ContainsKey("STELLA_$name")) { throw "Missing models.env field $name" }
    }
    $settings.LOCAL_PASSWORD = (Get-Content "$LocalRoot/local.key" -Raw).Trim()
    $settings.MQ_HOSTNAME = (Get-Content "$LocalRoot/mq-hostname" -Raw).Trim()
    $settings.SSH_DIR = (Resolve-Path "$LocalRoot/git-ssh").Path.Replace('\','/')
    $projects.stella = @('-f',"$PSScriptRoot/compose.yaml")
    if ($Compare) {
        $settings.SAMPLES_FILE = (Resolve-Path "$LocalRoot/samples.txt").Path.Replace('\','/')
        $names = @(Get-Content $settings.SAMPLES_FILE -Encoding UTF8)
        if (!$names.Count) { throw 'Empty samples.txt' }
        foreach ($name in $names) {
            if ($name -notmatch '^[\w.-]+$' -or !(Test-Path -LiteralPath "$($settings.CACHE_DIR)/deepwiki_cache_local_local_${name}_zh.json")) {
                throw 'Invalid sample name or missing local Chinese wiki cache'
            }
        }
        $projects.stella += @('-f',"$PSScriptRoot/compare.yaml")
    }
}
$previous = @{}
try {
    foreach ($k in $settings.Keys) {
        $previous[$k] = [Environment]::GetEnvironmentVariable($k)
        [Environment]::SetEnvironmentVariable($k,$settings[$k])
    }
    $options = switch ($Action) {
        'up' { 'up','-d','--wait','--wait-timeout','150' }
        'check' { 'config','--quiet' }
        default { $Action }
    }
    foreach ($files in $projects.Values) {
        Invoke-DockerChecked compose @files @options
    }
} finally {
    foreach ($k in $previous.Keys) { [Environment]::SetEnvironmentVariable($k,$previous[$k]) }
}

# Creates .env with random secrets, or adds the ones an older .env is missing.
# Values that are already set are never changed.
# Usage: powershell -ExecutionPolicy Bypass -File setup.ps1
$ErrorActionPreference = 'Stop'
$envFile = Join-Path $PSScriptRoot '.env'

function New-RandomHex([int]$Bytes) {
    $buffer = New-Object byte[] $Bytes
    $generator = [Security.Cryptography.RandomNumberGenerator]::Create()
    $generator.GetBytes($buffer)
    $generator.Dispose()
    -join ($buffer | ForEach-Object { $_.ToString('x2') })
}

if (-not (Test-Path -LiteralPath $envFile)) {
    Copy-Item -LiteralPath (Join-Path $PSScriptRoot '.env.example') -Destination $envFile
    Write-Host 'Created .env.'
}
$lines = [Collections.Generic.List[string]]@([IO.File]::ReadAllLines($envFile))

function Get-Setting([string]$Name) {
    $found = @($lines | Where-Object { $_.StartsWith("$Name=") })
    if ($found.Count) { $found[-1].Substring($Name.Length + 1).Trim() } else { '' }
}

$wanted = [ordered]@{
    POSTGRES_PASSWORD    = New-RandomHex 16
    FINGERPRINT_KEY      = New-RandomHex 32
    ADMIN_USERNAME       = 'admin'
    ADMIN_PASSWORD       = New-RandomHex 10
    SESSION_SECRET       = New-RandomHex 32
    SAMPLE_AGENT_API_KEY = "amk_$(New-RandomHex 5)_$(New-RandomHex 24)"
}
$added = @()
foreach ($name in $wanted.Keys) {
    if (Get-Setting $name) { continue }
    $line = "$name=$($wanted[$name])"
    $index = $lines.FindLastIndex([Predicate[string]] { param($existing) $existing.StartsWith("$name=") })
    if ($index -ge 0) { $lines[$index] = $line } else { $lines.Add($line) }
    $added += $name
}
if ($added.Count) {
    # No byte order mark: Docker Compose would read it as part of the first name.
    [IO.File]::WriteAllLines($envFile, $lines, (New-Object Text.UTF8Encoding $false))
    Write-Host "Set: $($added -join ' ')"
} else {
    Write-Host 'Every secret was already set. Nothing was changed.'
}
Write-Host ''
Write-Host 'Sign in to the Admin Console with:'
Write-Host "  Username: $(Get-Setting 'ADMIN_USERNAME')"
Write-Host "  Password: $(Get-Setting 'ADMIN_PASSWORD')"
Write-Host 'Both are also in the .env file.'

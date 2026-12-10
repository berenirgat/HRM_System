param(
    [ValidateRange(1, 65535)]
    [int]$Port = 8002
)

$python = Join-Path $PSScriptRoot '.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $python)) {
    throw 'Create the project virtual environment and install requirements.txt first.'
}

$secureKey = Read-Host 'Paste your OpenAI secret key and press Enter' -AsSecureString
$apiKey = [System.Net.NetworkCredential]::new('', $secureKey).Password.Trim()
if ($apiKey -notmatch '^sk-\S+$') {
    throw 'Enter the full secret beginning with sk-. The key ID from the dashboard does not work.'
}

$previousKey = $env:OPENAI_API_KEY
try {
    $env:OPENAI_API_KEY = $apiKey
    & $python -m uvicorn run_local:app --app-dir $PSScriptRoot --host 127.0.0.1 --port $Port
}
finally {
    $env:OPENAI_API_KEY = $previousKey
}

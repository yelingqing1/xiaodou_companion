param(
    [switch]$Check,
    [switch]$Test
)

$ErrorActionPreference = 'Stop'
Push-Location -LiteralPath $PSScriptRoot
try {
    $venvPython = Join-Path $PSScriptRoot '.venv\Scripts\python.exe'
    if (-not (Test-Path -LiteralPath $venvPython)) {
        $localPython = Get-ChildItem -Path '.local\python\cpython-3.12*\python.exe' -ErrorAction SilentlyContinue |
            Select-Object -First 1
        if ($localPython) {
            & $localPython.FullName -m venv .venv
        } else {
            & py -3.12 -m venv .venv
        }
        if ($LASTEXITCODE -ne 0) { throw 'Could not create the virtual environment. Check your Python 3.12 installation.' }
    }

    if (-not (Test-Path -LiteralPath 'vendor\mcp-calculator\mcp_pipe.py')) {
        throw 'The official bridge is missing. See the setup commands in README.md.'
    }
    $dependencyCheck = @'
from importlib.util import find_spec
import sys

sys.exit(any(find_spec(name) is None for name in ('cachetools', 'dotenv', 'mcp', 'pydantic', 'websockets')))
'@
    & $venvPython -c $dependencyCheck
    if ($LASTEXITCODE -ne 0) {
        & $venvPython -m pip install -r requirements.txt
        if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    }
    & $venvPython -m pip check 1>$null
    if ($LASTEXITCODE -ne 0) { throw 'The virtual environment has incompatible dependencies. Review requirements.txt.' }

    if ($Test) {
        & $venvPython -X utf8 -m unittest discover -s tests -v
        exit $LASTEXITCODE
    }
    if (-not (Test-Path -LiteralPath '.env') -and -not $env:MCP_ENDPOINT) {
        Copy-Item -LiteralPath '.env.example' -Destination '.env'
        throw 'Created .env. Set MCP_ENDPOINT locally, then run this script again.'
    }
    $launchOptions = @()
    if ($Check) { $launchOptions += '--check' }
    & $venvPython -X utf8 run_xiaozhi.py @launchOptions
    exit $LASTEXITCODE
} finally {
    Pop-Location
}

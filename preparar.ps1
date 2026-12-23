# Lançador Windows PowerShell do preparador guiado (preparar.py).
# Não embute URL fixa com dono: em uso fora do clone exige $env:KIT_REPO_URL = "https://..."
[CmdletBinding()]
param(
    [Parameter(ValueFromRemainingArguments = $true)]
    [string[]]$Resto
)

$ErrorActionPreference = 'Stop'

function Test-ReparsePoint {
    param([string]$Caminho)
    if (-not (Test-Path -LiteralPath $Caminho)) { return $false }
    $item = Get-Item -LiteralPath $Caminho -Force
    return [bool]($item.Attributes -band [IO.FileAttributes]::ReparsePoint)
}

$pyCmd = $null
if (Get-Command py -ErrorAction SilentlyContinue) {
    $pyCmd = 'py'
} elseif (Get-Command python -ErrorAction SilentlyContinue) {
    $pyCmd = 'python'
} else {
    Write-Error 'Python (py ou python) não encontrado no PATH.'
    exit 1
}

$scriptLocal = Join-Path $PSScriptRoot 'preparar.py'
if ((Test-Path -LiteralPath $scriptLocal -PathType Leaf) -and -not (Test-ReparsePoint $scriptLocal)) {
    & $pyCmd -X utf8 $scriptLocal @Resto
    exit $LASTEXITCODE
}

if (-not (Get-Command git -ErrorAction SilentlyContinue)) {
    Write-Error 'git não encontrado no PATH para baixar o pacote.'
    exit 1
}

$repoUrl = $env:KIT_REPO_URL
if ([string]::IsNullOrWhiteSpace($repoUrl) -or -not ($repoUrl -like 'https://*') -or ($repoUrl -match '[\s"''\x00-\x1F]')) {
    Write-Error 'Defina $env:KIT_REPO_URL começando com https:// (sem espaços, aspas ou controles) quando rodar este script fora do clone.'
    exit 1
}

$canal = if ([string]::IsNullOrWhiteSpace($env:KIT_CANAL)) { 'v4' } else { $env:KIT_CANAL }
if ($canal -notmatch '^[A-Za-z0-9_][A-Za-z0-9_.-]*\z') {
    Write-Error 'Valor de $env:KIT_CANAL inválido.'
    exit 1
}

$destino = if ([string]::IsNullOrWhiteSpace($env:KIT_DIR)) { Join-Path $HOME 'claude-kit' } else { $env:KIT_DIR }
if (Test-ReparsePoint $destino) {
    Write-Error "Pasta destino recusada por ser link simbólico / reparse point: $destino"
    exit 1
}

if (-not (Test-Path -LiteralPath (Join-Path $destino '.git'))) {
    git clone -b $canal -- $repoUrl $destino
    if ($LASTEXITCODE -ne 0) {
        exit $LASTEXITCODE
    }
}

$scriptClonado = Join-Path $destino 'preparar.py'
if ((Test-ReparsePoint $scriptClonado) -or -not (Test-Path -LiteralPath $scriptClonado -PathType Leaf)) {
    Write-Error "preparar.py ausente ou reparse point em $destino."
    exit 1
}
& $pyCmd -X utf8 $scriptClonado @Resto
exit $LASTEXITCODE

<#
.SYNOPSIS
    OwlLens task runner for Windows (equivalent to the Makefile).

.EXAMPLE
    .\owl setup                     # create .venv and install dependencies
    .\owl generate                  # 10,000 clients, seed 42 -> data\bronze
    .\owl generate --clients 2000   # any extra flags go to the generator
    .\owl test
#>
param(
    [Parameter(Position = 0)]
    [ValidateSet("help", "setup", "generate", "test", "lint", "format", "clean", "all")]
    [string]$Task = "help",

    [Parameter(Position = 1, ValueFromRemainingArguments = $true)]
    [string[]]$Rest
)

$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot
$Py = Join-Path $PSScriptRoot ".venv\Scripts\python.exe"

function Assert-Venv {
    if (-not (Test-Path $Py)) {
        throw "No existe .venv. Ejecuta primero: .\owl setup"
    }
}

function Invoke-Py {
    & $Py @args
    if ($LASTEXITCODE -ne 0) { throw "Fallo: python $args" }
}

switch ($Task) {
    "help" {
        Write-Host "OwlLens - tareas disponibles:" -ForegroundColor Cyan
        Write-Host "  setup     Crea .venv (Python 3.11) e instala dependencias"
        Write-Host "  generate  Genera los datos sinteticos en data\bronze (acepta flags extra)"
        Write-Host "  test      Ejecuta los tests"
        Write-Host "  lint      Revisa el estilo del codigo (ruff)"
        Write-Host "  format    Formatea el codigo (ruff format)"
        Write-Host "  clean     Borra datos generados y caches"
        Write-Host "  all       generate + test"
    }
    "setup" {
        if (-not (Test-Path $Py)) {
            if (Get-Command py -ErrorAction SilentlyContinue) { py -3.11 -m venv .venv }
            else { python -m venv .venv }
        }
        if (-not (Test-Path $Py)) { throw "No se pudo crear .venv. Revisa que Python 3.11 este instalado." }
        Invoke-Py -m pip install --upgrade pip
        Invoke-Py -m pip install -r requirements-dev.txt
        Write-Host "Listo. Siguiente paso: .\owl generate" -ForegroundColor Green
    }
    "generate" { Assert-Venv; Invoke-Py -m generator @Rest }
    "test"     { Assert-Venv; Invoke-Py -m pytest @Rest }
    "lint"     { Assert-Venv; Invoke-Py -m ruff check generator tests; Invoke-Py -m ruff format --check generator tests }
    "format"   { Assert-Venv; Invoke-Py -m ruff format generator tests; Invoke-Py -m ruff check --fix generator tests }
    "clean" {
        foreach ($p in @("data\bronze", "data\ground_truth", ".pytest_cache", ".ruff_cache")) {
            if (Test-Path $p) { Remove-Item -Recurse -Force $p; Write-Host "Borrado $p" }
        }
        Get-ChildItem -Recurse -Directory -Filter "__pycache__" | Remove-Item -Recurse -Force
    }
    "all" { Assert-Venv; Invoke-Py -m generator; Invoke-Py -m pytest }
}

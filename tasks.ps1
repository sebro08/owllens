<#
.SYNOPSIS
    OwlLens task runner for Windows (equivalent to the Makefile).

.EXAMPLE
    .\owl setup                     # create .venv and install dependencies
    .\owl generate                  # 10,000 clients, seed 42 -> data\bronze
    .\owl generate --clients 2000   # any extra flags go to the generator
    .\owl dbt                       # build silver and gold with dbt (models + tests)
    .\owl dbt --select silver       # any extra flags go to "dbt build"
    .\owl ml                        # features + transaction classifier + risk model (MLflow)
    .\owl ml train                  # only one step: features | classify | train | all
    .\owl mlflow-ui                 # MLflow UI at http://localhost:5000
    .\owl score                     # batch scoring of the whole portfolio -> data\scores
    .\owl dashboard                 # Streamlit dashboard at http://localhost:8501
    .\owl pipeline                  # generate + dbt + ml
    .\owl test
#>
param(
    [Parameter(Position = 0)]
    [ValidateSet("help", "setup", "generate", "dbt", "docs", "ml", "mlflow-ui", "score", "dashboard", "pipeline", "test", "lint",
                 "format", "airflow-up", "airflow-down", "clean", "all")]
    [string]$Task = "help",

    [Parameter(Position = 1, ValueFromRemainingArguments = $true)]
    [string[]]$Rest
)

$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot
$Py = Join-Path $PSScriptRoot ".venv\Scripts\python.exe"
$Dbt = Join-Path $PSScriptRoot ".venv\Scripts\dbt.exe"

# dbt and DuckDB read the data folder from OWL_DATA_DIR (absolute path, forward slashes).
$env:OWL_DATA_DIR = ($PSScriptRoot -replace '\\', '/') + "/data"
$Compose = "orchestration\docker-compose.yml"

function Assert-Venv {
    if (-not (Test-Path $Py)) {
        throw "No existe .venv. Ejecuta primero: .\owl setup"
    }
}

function Invoke-Py {
    & $Py @args
    if ($LASTEXITCODE -ne 0) { throw "Fallo: python $args" }
}

function Invoke-Dbt {
    # dbt runs from the dbt folder and uses the project's own profiles.yml.
    New-Item -ItemType Directory -Force -Path "data\warehouse", "data\gold" | Out-Null
    Push-Location (Join-Path $PSScriptRoot "dbt")
    try {
        & $Dbt @args --profiles-dir .
        if ($LASTEXITCODE -ne 0) { throw "Fallo: dbt $args" }
    }
    finally { Pop-Location }
}

switch ($Task) {
    "help" {
        Write-Host "OwlLens - tareas disponibles:" -ForegroundColor Cyan
        Write-Host "  setup         Crea .venv (Python 3.11) e instala dependencias"
        Write-Host "  generate      Genera los datos sinteticos en data\bronze (acepta flags extra)"
        Write-Host "  dbt           Construye silver y gold con dbt: seeds, modelos y tests (acepta flags de dbt build)"
        Write-Host "  docs          Genera la documentacion de dbt y la abre en http://localhost:8081"
        Write-Host "  ml            ML: features, clasificador, modelo de riesgo y scoring (acepta un paso: features|classify|train|score)"
        Write-Host "  mlflow-ui     Abre la interfaz de MLflow en http://localhost:5000 (experimentos)"
        Write-Host "  score         Scoring por lotes de toda la cartera con el modelo campeon (data\scores)"
        Write-Host "  dashboard     Abre el dashboard de Streamlit en http://localhost:8501"
        Write-Host "  pipeline      generate + dbt + ml (incluye el scoring)"
        Write-Host "  test          Ejecuta los tests de Python"
        Write-Host "  lint          Revisa el estilo del codigo (ruff)"
        Write-Host "  format        Formatea el codigo (ruff format)"
        Write-Host "  airflow-up    Levanta Airflow en Docker (UI en http://localhost:8080)"
        Write-Host "  airflow-down  Detiene Airflow"
        Write-Host "  clean         Borra datos generados y caches"
        Write-Host "  all           pipeline + test"
    }
    "setup" {
        if (-not (Test-Path $Py)) {
            if (Get-Command py -ErrorAction SilentlyContinue) { py -3.11 -m venv .venv }
            else { python -m venv .venv }
        }
        if (-not (Test-Path $Py)) { throw "No se pudo crear .venv. Revisa que Python 3.11 este instalado." }
        Invoke-Py -m pip install --upgrade pip
        Invoke-Py -m pip install -r requirements-dev.txt
        Write-Host "Listo. Siguiente paso: .\owl pipeline" -ForegroundColor Green
    }
    "generate" { Assert-Venv; Invoke-Py -m generator @Rest }
    "dbt"      { Assert-Venv; Invoke-Dbt build @Rest }
    "docs"     { Assert-Venv; Invoke-Dbt docs generate; Invoke-Dbt docs serve --port 8081 }
    "ml"       { Assert-Venv; Invoke-Py -m ml @Rest }
    "mlflow-ui" {
        Assert-Venv
        # Same local store the ML code writes to (mlruns\mlflow.db). Stop with Ctrl+C.
        Write-Host "MLflow UI en http://localhost:5000 (Ctrl+C para detener)" -ForegroundColor Green
        Invoke-Py -m mlflow ui --backend-store-uri "sqlite:///mlruns/mlflow.db" --port 5000
    }
    "score"    { Assert-Venv; Invoke-Py -m ml score @Rest }
    "dashboard" {
        Assert-Venv
        # Run from the repo root so Streamlit finds .streamlit\config.toml (theme and fonts). Stop with Ctrl+C.
        Write-Host "Dashboard en http://localhost:8501 (Ctrl+C para detener)" -ForegroundColor Green
        Invoke-Py -m streamlit run dashboard/app.py --server.port 8501 @Rest
    }
    "pipeline" { Assert-Venv; Invoke-Py -m generator @Rest; Invoke-Dbt build; Invoke-Py -m ml }
    "test"     { Assert-Venv; Invoke-Py -m pytest @Rest }
    "lint" {
        Assert-Venv
        Invoke-Py -m ruff check generator ml tests orchestration dashboard
        Invoke-Py -m ruff format --check generator ml tests orchestration dashboard
    }
    "format" {
        Assert-Venv
        Invoke-Py -m ruff format generator ml tests orchestration dashboard
        Invoke-Py -m ruff check --fix generator ml tests orchestration dashboard
    }
    "airflow-up" {
        docker compose -f $Compose up --build -d
        if ($LASTEXITCODE -ne 0) { throw "Fallo: docker compose up" }
        Write-Host "Airflow arrancando. Abre http://localhost:8080 en 1-2 minutos." -ForegroundColor Green
    }
    "airflow-down" { docker compose -f $Compose down }
    "clean" {
        # mlruns (experiment history) is kept on purpose; delete it by hand to start over.
        foreach ($p in @("data\bronze", "data\ground_truth", "data\silver", "data\gold", "data\warehouse", "data\ml", "data\scores",
                         "dbt\target", "dbt\logs", ".pytest_cache", ".ruff_cache")) {
            if (Test-Path $p) { Remove-Item -Recurse -Force $p; Write-Host "Borrado $p" }
        }
        Get-ChildItem -Recurse -Directory -Filter "__pycache__" | Remove-Item -Recurse -Force
    }
    "all" { Assert-Venv; Invoke-Py -m generator; Invoke-Dbt build; Invoke-Py -m ml; Invoke-Py -m pytest }
}

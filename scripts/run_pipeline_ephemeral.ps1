<#
.SYNOPSIS
    Executa o pipeline completo em modo efemero (Liga -> Processa -> Desliga).
.DESCRIPTION
    Mantem apenas `postgres` e `streamlit` ativos (~160 MB RAM ocioso), sobe os motores
    pesados (`seaweedfs`, `kafka`, `spark-master`, `spark-worker`) apenas durante a coleta
    e processamento (~60-90s), dispara os alertas do Telegram e para os containers pesados
    no bloco `finally` para devolver a RAM ao Windows.
#>

param(
    [switch]$StopAllAfterRun
)

$ErrorActionPreference = "Continue"

$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$LogsDir = Join-Path $RepoRoot "logs"
$LogFile = Join-Path $LogsDir "ephemeral_pipeline.log"
$LockFile = Join-Path $LogsDir ".pipeline.lock"

New-Item -ItemType Directory -Path $LogsDir -Force | Out-Null

function Write-Log {
    param([string]$Message, [string]$Level = "INFO")
    $ts = Get-Date -Format "yyyy-MM-dd HH:mm:ss"
    $line = "[$ts] [$Level] $Message"
    Write-Output $line
    Add-Content -Path $LogFile -Value $line -Encoding UTF8
}

function Trim-LogFile {
    if (Test-Path $LogFile) {
        $lines = Get-Content -Path $LogFile -ErrorAction SilentlyContinue
        if ($lines.Count -gt 600) {
            $lines | Select-Object -Last 400 | Set-Content -Path $LogFile -Encoding UTF8
        }
    }
}

function Wait-DockerReady {
    param([int]$TimeoutSeconds = 120)
    $deadline = (Get-Date).AddSeconds($TimeoutSeconds)
    while ((Get-Date) -lt $deadline) {
        docker info *> $null
        if ($LASTEXITCODE -eq 0) {
            return $true
        }
        Write-Log "Aguardando Docker Desktop iniciar..."
        Start-Sleep -Seconds 5
    }
    return $false
}

function Wait-ContainersHealthy {
    param(
        [string[]]$ContainerNames,
        [int]$TimeoutSeconds = 120
    )
    $deadline = (Get-Date).AddSeconds($TimeoutSeconds)
    while ((Get-Date) -lt $deadline) {
        $allHealthy = $true
        foreach ($name in $ContainerNames) {
            $status = (docker inspect -f "{{.State.Health.Status}}" $name 2>$null)
            if ($LASTEXITCODE -ne 0 -or $status.Trim() -ne "healthy") {
                $allHealthy = $false
                break
            }
        }
        if ($allHealthy) {
            return $true
        }
        Start-Sleep -Seconds 3
    }
    return $false
}

function Invoke-Step {
    param(
        [string]$StepName,
        [scriptblock]$Action
    )
    Write-Log "Iniciando etapa: $StepName"
    & $Action 2>&1 | ForEach-Object {
        $text = $_.ToString()
        if ($text.Trim().Length -gt 0) {
            Add-Content -Path $LogFile -Value $text -Encoding UTF8
        }
    }
    if ($LASTEXITCODE -ne 0) {
        throw "Etapa '$StepName' falhou com codigo de saida $LASTEXITCODE"
    }
    Write-Log "Etapa concluida com sucesso: $StepName"
}

# Evita execucoes simultaneas (expira lock antigo > 30 min)
if (Test-Path $LockFile) {
    $lockAge = (Get-Date) - (Get-Item $LockFile).LastWriteTime
    if ($lockAge.TotalMinutes -lt 30) {
        Write-Log "Pipeline ja esta em execucao (lock ativo ha $([int]$lockAge.TotalMinutes) min). Abortando." "WARN"
        exit 0
    }
    Remove-Item -Path $LockFile -Force -ErrorAction SilentlyContinue
}

Set-Content -Path $LockFile -Value $PID -Encoding UTF8
Push-Location $RepoRoot
$exitCode = 0

try {
    Write-Log "========== INICIO PIPELINE EFEMERO =========="

    if (-not (Wait-DockerReady -TimeoutSeconds 120)) {
        throw "Docker Desktop nao respondeu dentro de 120 segundos."
    }

    Invoke-Step "Subir motores de processamento" {
        docker compose up -d postgres streamlit seaweedfs seaweedfs-init kafka kafka-init spark-master spark-worker
    }

    Write-Log "Aguardando healthcheck dos containers..."
    $healthy = Wait-ContainersHealthy -ContainerNames @("ps-postgres", "ps-seaweedfs", "ps-kafka", "ps-spark-master", "ps-spark-worker") -TimeoutSeconds 120
    if (-not $healthy) {
        throw "Um ou mais containers nao ficaram saudaveis dentro de 120 segundos."
    }

    Invoke-Step "Coletor (Wishlist -> Kafka)" {
        docker compose --profile jobs run --rm collector
    }

    Invoke-Step "Spark Kafka -> Bronze Delta" {
        docker compose exec -T spark-master /opt/spark/bin/spark-submit --master spark://spark-master:7077 /opt/spark/jobs/kafka_to_bronze.py
    }

    Invoke-Step "Spark Bronze -> Silver Delta" {
        docker compose exec -T spark-master /opt/spark/bin/spark-submit --master spark://spark-master:7077 /opt/spark/jobs/bronze_to_silver.py
    }

    Invoke-Step "Spark Silver -> Gold Delta + Postgres" {
        docker compose exec -T spark-master /opt/spark/bin/spark-submit --master spark://spark-master:7077 /opt/spark/jobs/silver_to_gold.py
    }

    Invoke-Step "Alertas Telegram (idempotencia 24h)" {
        docker compose --profile jobs run --rm alerts
    }

    Write-Log "========== PIPELINE EFEMERO CONCLUIDO COM SUCESSO =========="
}
catch {
    $exitCode = 1
    Write-Log "ERRO NO PIPELINE: $($_.Exception.Message)" "ERROR"
}
finally {
    Write-Log "Encerrando containers pesados para liberar RAM..."
    docker compose stop kafka spark-worker spark-master seaweedfs airflow-webserver airflow-scheduler *> $null

    if ($StopAllAfterRun) {
        Write-Log "Flag -StopAllAfterRun ativa: parando tambem streamlit e postgres."
        docker compose stop streamlit postgres *> $null
    } else {
        Write-Log "Mantendo apenas ps-postgres e ps-streamlit ativos (~160 MB RAM)."
    }

    Pop-Location
    Remove-Item -Path $LockFile -Force -ErrorAction SilentlyContinue
    Trim-LogFile
}

exit $exitCode

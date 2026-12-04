<#
.SYNOPSIS
    Registra (ou remove) a tarefa agendada do Windows para rodar o Price Scrapper a cada 6 horas.
.EXAMPLE
    .\scripts\register_windows_task.ps1
    .\scripts\register_windows_task.ps1 -IntervalHours 6 -StartHour 6
    .\scripts\register_windows_task.ps1 -Unregister
#>

param(
    [string]$TaskName = "PriceScrapperEvery6Hours",
    [int]$IntervalHours = 6,
    [int]$StartHour = 6,
    [switch]$StopAllAfterRun,
    [switch]$Unregister
)

$ErrorActionPreference = "Stop"

if ($Unregister) {
    if (Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue) {
        Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false
        Write-Host "[OK] Tarefa '$TaskName' removida do Agendador de Tarefas." -ForegroundColor Yellow
    } else {
        Write-Host "[INFO] Tarefa '$TaskName' nao encontrada."
    }
    exit 0
}

$ScriptPath = (Resolve-Path (Join-Path $PSScriptRoot "run_pipeline_ephemeral.ps1")).Path
$ExtraArgs = if ($StopAllAfterRun) { " -StopAllAfterRun" } else { "" }

$Action = New-ScheduledTaskAction `
    -Execute "powershell.exe" `
    -Argument "-NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File `"$ScriptPath`"$ExtraArgs"

$StartTime = (Get-Date).Date.AddHours($StartHour)
$Trigger = New-ScheduledTaskTrigger `
    -Once `
    -At $StartTime `
    -RepetitionInterval (New-TimeSpan -Hours $IntervalHours)

$Settings = New-ScheduledTaskSettingsSet `
    -AllowStartIfOnBatteries `
    -DontStopIfGoingOnBatteries `
    -StartWhenAvailable `
    -MultipleInstances IgnoreNew `
    -ExecutionTimeLimit (New-TimeSpan -Minutes 20)

$Principal = New-ScheduledTaskPrincipal `
    -UserId "$env:USERDOMAIN\$env:USERNAME" `
    -LogonType Interactive `
    -RunLevel Limited

Register-ScheduledTask `
    -TaskName $TaskName `
    -Action $Action `
    -Trigger $Trigger `
    -Settings $Settings `
    -Principal $Principal `
    -Description "Executa o pipeline efemero Price Scrapper a cada ${IntervalHours}h e libera a RAM mantendo apenas Postgres e Streamlit ativos." `
    -Force | Out-Null

Write-Host "[OK] Tarefa '$TaskName' registrada com sucesso!" -ForegroundColor Green
Write-Host "     Intervalo : a cada $IntervalHours hora(s) (StartWhenAvailable ativo)"
Write-Host "     Script    : $ScriptPath"
Write-Host "     Log local : $(Join-Path (Split-Path $PSScriptRoot -Parent) 'logs\ephemeral_pipeline.log')"
Write-Host ""
Write-Host "Dica: para testar agora via Agendador de Tarefas, execute:"
Write-Host "      Start-ScheduledTask -TaskName '$TaskName'"

<#
.SYNOPSIS
    Добавляет на эту машину ещё один раннер GitHub Actions для хаба SvZAVCoding/z-ai-runner.

.DESCRIPTION
    Один зарегистрированный раннер выполняет одну джобу за раз. Вторая (и последующая)
    регистрация на той же машине даёт GitHub возможность вести две джобы одновременно:
    зонт runner-hub раскладывает свои четыре джобы ворот на свободные раннеры.

    Скрипт: скачивает архив раннера той же версии, на которой работает NBK-HOME,
    сверяет контрольную сумму, настраивает раннер в отдельном каталоге с отдельным
    рабочим каталогом (чек-ауты двух раннеров не пересекаются), запускает его и
    кладёт в автозагрузку пользователя ярлык запуска, чтобы раннер поднимался после
    перезагрузки. Права администратора не нужны. Секреты на машине не хранятся:
    токен регистрации одноразовый и живёт один час.

.PARAMETER Number
    Номер нового раннера. 2 — имя NBK-HOME-2, каталог O:\z.AI\Projects\_runner-2.
.PARAMETER Token
    Токен регистрации со страницы
    https://github.com/SvZAVCoding/z-ai-runner/settings/actions/runners/new
    (строка после --token в примере команды). Если не задан — скрипт попросит вставить.
.PARAMETER HubRoot
    Корень проектов, где лежит и рабочий каталог NBK-HOME (по умолчанию O:\z.AI\Projects).
.PARAMETER Version
    Версия раннера (по умолчанию 2.338.2 — та, на которой работает NBK-HOME).
.PARAMETER NoStart
    Только настроить раннера, не запускать и не добавлять в автозагрузку.

.EXAMPLE
    .\add-runner.ps1 -Number 2 -Token AAKBFC...
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)][int]$Number,
    [string]$Token,
    [string]$HubRoot = 'O:\z.AI\Projects',
    [string]$Version = '2.338.2',
    [switch]$NoStart
)

$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'

$RepoUrl = 'https://github.com/SvZAVCoding/z-ai-runner'
$RunnerPage = "$RepoUrl/settings/actions/runners/new"
# Контрольная сумма архива со страницы релиза actions/runner (digest актива).
$Checksums = @{
    '2.338.2' = 'a1f17aa987fc8158bc7521d284912267a0d01b7c2c4684b33c86783b5e8221cc'
}
$MinFreeGb = 12

$Name = "NBK-HOME-$Number"
$Dir = Join-Path $HubRoot "_runner-$Number"
$Work = Join-Path $Dir '_work'
$Zip = Join-Path $env:TEMP "actions-runner-win-x64-$Version.zip"
$Url = "https://github.com/actions/runner/releases/download/v$Version/actions-runner-win-x64-$Version.zip"

function Fail([string]$Text) {
    Write-Host ""
    Write-Host "ОШИБКА: $Text" -ForegroundColor Red
    exit 1
}

Write-Host "=== Раннер $Name для хаба z-ai-runner ===" -ForegroundColor Cyan
if ($Number -lt 2) { Fail "номер должен быть 2 или больше (NBK-HOME уже существует)" }
if (-not $Checksums.ContainsKey($Version)) { Fail "для версии $Version нет контрольной суммы; известны: $($Checksums.Keys -join ', ')" }
if (Test-Path -LiteralPath $Dir) { Fail "каталог $Dir уже существует — удалите его или выберите другой номер" }
if (-not (Test-Path -LiteralPath $HubRoot)) { Fail "каталог $HubRoot не найден" }
if (-not $env:PROCESSOR_ARCHITECTURE.Contains('64')) { Fail "нужна 64-разрядная Windows" }

# --- Что есть на машине ---
$Cores = [int]$env:NUMBER_OF_PROCESSORS
$RamGb = [math]::Round((Get-CimInstance Win32_ComputerSystem).TotalPhysicalMemory / 1GB, 1)
$Drive = (Get-PSDrive -Name ([IO.Path]::GetPathRoot($HubRoot).TrimEnd('\').TrimEnd(':')))
$FreeGb = [math]::Round($Drive.Free / 1GB, 1)
Write-Host "Ядра процессора: $Cores | память: $RamGb ГБ | свободно на диске $($Drive.Name): $FreeGb ГБ"
if ($FreeGb -lt $MinFreeGb) {
    Write-Host "ВНИМАНИЕ: свободно меньше $MinFreeGb ГБ. Новому раннеру нужна своя папка сборки GWAR (несколько ГБ)." -ForegroundColor Yellow
    Write-Host "Освободите место и запустите скрипт снова, либо продолжайте на свой риск." -ForegroundColor Yellow
    $Answer = Read-Host "Продолжить? (да/нет)"
    if ($Answer -ne 'да') { Fail "остановлено по вашему выбору" }
}
$Advice = if ($Cores -ge 8 -and $RamGb -ge 16) { 2 } elseif ($Cores -ge 4) { 1 } else { 0 }
Write-Host "Рекомендуемое число дополнительных раннеров для этой машины: $Advice"

# --- Токен регистрации ---
if (-not $Token) {
    Write-Host ""
    Write-Host "Откройте страницу: $RunnerPage"
    Write-Host "Скопируйте токен регистрации (длинная строка после --token в примере команды)."
    $Token = (Read-Host "Вставьте токен").Trim()
}
if ($Token.Length -lt 20) { Fail "похоже, это не токен регистрации (слишком короткий)" }

# --- Архив раннера ---
Write-Host ""
Write-Host "Скачиваю архив раннера $Version..."
if (Test-Path -LiteralPath $Zip) { Remove-Item -LiteralPath $Zip -Force }
Invoke-WebRequest -Uri $Url -OutFile $Zip -UseBasicParsing
$Hash = (Get-FileHash -LiteralPath $Zip -Algorithm SHA256).Hash.ToLowerInvariant()
if ($Hash -ne $Checksums[$Version]) {
    Remove-Item -LiteralPath $Zip -Force
    Fail "контрольная сумма архива не совпала ($Hash) — архив удалён, ничего не настроено"
}
Write-Host "Контрольная сумма совпала."
Expand-Archive -LiteralPath $Zip -DestinationPath $Dir -Force
Remove-Item -LiteralPath $Zip -Force
Write-Host "Архив распакован в $Dir"

# --- Настройка ---
Write-Host ""
Write-Host "Регистрирую раннер $Name (одноразовый токен передаётся только средствам настройки GitHub)..."
$Config = Join-Path $Dir 'config.cmd'
& $Config --unattended --url $RepoUrl --token $Token --name $Name --work $Work
if ($LASTEXITCODE -ne 0) { Fail "настройка раннера не удалась (код $LASTEXITCODE). Токен живёт один час — возьмите новый на $RunnerPage и запустите скрипт снова" }
$Token = $null
if (Test-Path -LiteralPath (Join-Path $Dir 'svc.cmd')) {
    Write-Host "В этом каталоге есть svc.cmd: служба ставится командой `"$Config`" → svc.cmd install из окна PowerShell с правами администратора."
}

if ($NoStart) {
    Write-Host ""
    Write-Host "Раннер $Name настроен, но не запущен. Запуск: $Dir\run.cmd" -ForegroundColor Green
    exit 0
}

# --- Запуск и автозагрузка ---
$RunCmd = Join-Path $Dir 'run.cmd'
$Launcher = Join-Path ([Environment]::GetFolderPath('Startup')) "start-$Name.cmd"
$Lines = @('@echo off', "cd /d `"$Dir`"", "start `"$Name`" /min `"$RunCmd`"")
Set-Content -LiteralPath $Launcher -Value $Lines -Encoding ASCII
Start-Process -FilePath $Launcher -WindowStyle Minimized
Write-Host ""
Write-Host "Раннер $Name запущен (свёрнутое окно) и добавлен в автозагрузку: $Launcher" -ForegroundColor Green
Write-Host "Проверка: $RepoUrl/settings/actions/runners — в списке должен появиться $Name со статусом Idle."
Write-Host "Остановить: закрыть окно $Name. Убрать из автозагрузки: удалить файл $Launcher."
Write-Host "Полное удаление раннера: $Dir\config.cmd remove --token <токен удаления со страницы раннеров>, затем удалить каталог $Dir."

<#
.SYNOPSIS
    Чинит кэши раннеров, запущенных из одного каталога: чистит общий _actions и _temp.

.DESCRIPTION
    Прогон №72 зонта (M-0009, раунд 36) показал: все четыре раннера запущены из
    одного каталога установки (O:\z.AI\Projects) и делят три общих каталога —
    _actions (распакованные действия), _temp (командные файлы джоб и временные
    каталоги тестов) и _work (чек-ауты). При одновременных стартах джоб раннеры
    ломают друг другу распаковку действий («The process cannot access the file
    'O:\z.AI\Projects\_actions\_temp_...zip' because it is being used by another
    process», джоба падает на «Set up job»), а после падения в _actions остаются
    недораспакованные действия — дальше джобы падают уже по одной с «Can't find
    'action.yml' ... under 'O:\z.AI\Projects\_actions\actions\checkout\...'».
    Тесты, пишущие во временные каталоги (UI-TEAMs), тоже теряют файлы в общем
    _temp.

    Скрипт: находит каталоги run.cmd, которые запущены прямо сейчас (процессы
    Runner.Worker.exe), останавливает раннеры через run.cmd (удобный способ —
    Stop-Process по родителю; служб скрипт не трогает), удаляет общие каталоги
    _actions, _temp и _work, затем запускает раннеры снова — при первом старте
    каждый джобы действия распакуются заново и целиком. Права администратора
    не нужны. Скрипт не удаляет регистрации раннеров (config.cmd) и каталоги
    сборки (_tool, cargo-target).

    Надёжное решение — чтобы такого не повторялось: запускать каждый раннер из
    своего каталога установки, как это делает tools/add-runner.ps1
    (O:\z.AI\Projects\_runner-N): тогда _actions, _temp и _work у каждого свои.
    Разнос стартов джоб в зонте 1.4.7 смягчает проблему, но общий каталог остаётся
    узким местом.

.PARAMETER HubRoot
    Каталог, из которого запущены раннеры (по умолчанию O:\z.AI\Projects).

.EXAMPLE
    .\repair-runner-cache.ps1            # починить и запустить раннеры снова
    .\repair-runner-cache.ps1 -NoStart   # починить, но не запускать раннеры
#>
[CmdletBinding()]
param(
    [string]$HubRoot = 'O:\z.AI\Projects',
    [switch]$NoStart
)

$ErrorActionPreference = 'Stop'

function Fail([string]$Text) {
    Write-Host ""
    Write-Host "ОШИБКА: $Text" -ForegroundColor Red
    exit 1
}

Write-Host "=== Чинка кэшей раннеров в $HubRoot ===" -ForegroundColor Cyan
if (-not (Test-Path -LiteralPath $HubRoot)) { Fail "каталог $HubRoot не найден" }

# --- Какие раннеры запущены и откуда ---
$workers = Get-Process -Name 'Runner.Worker' -ErrorAction SilentlyContinue
$runners = @{}
foreach ($p in (Get-Process -Name 'run' -ErrorAction SilentlyContinue)) {
    $runners[$p.Path] = $true
}
$runCmds = @()
foreach ($w in $workers) {
    # путь к каталогу раннера: ...\Runner.Worker.exe лежит рядом с run.cmd
    $dir = Split-Path -Parent $w.Path
    $run = Join-Path $dir 'run.cmd'
    if ((Test-Path -LiteralPath $run) -and $runCmds -notcontains $run) { $runCmds += $run }
}
foreach ($path in $runners.Keys) {
    if ($runCmds -notcontains $path) { $runCmds += $path }
}
if ($runCmds.Count -eq 0) {
    Write-Host "Запущенных раннеров не нашёл (нет процессов Runner.Worker.exe)."
    Write-Host "Если раннеры стоят как службы — остановите их (services.msc, действия GitHubActions*) и запустите скрипт снова."
}

# --- Останов раннеров ---
$stopped = @()
foreach ($run in $runCmds) {
    $dir = Split-Path -Parent $run
    Write-Host "Останавливаю раннер: $run"
    Get-Process -Name 'run', 'Runner.Listener', 'Runner.Worker' -ErrorAction SilentlyContinue |
        Where-Object { (Split-Path -Parent $_.Path) -eq $dir } |
        Stop-Process -Force -ErrorAction SilentlyContinue
    $stopped += $run
}
Start-Sleep -Seconds 5
$left = Get-Process -Name 'Runner.Worker', 'Runner.Listener' -ErrorAction SilentlyContinue
if ($left) {
    Write-Host "ВНИМАНИЕ: остались процессы $($left.Count) — закройте их окна вручную и продолжайте." -ForegroundColor Yellow
    $answer = Read-Host "Продолжить чистку? (да/нет)"
    if ($answer -ne 'да') { Fail "остановлено по вашему выбору" }
}

# --- Чистка общих кэшей ---
foreach ($name in @('_actions', '_temp', '_work')) {
    $target = Join-Path $HubRoot $name
    if (Test-Path -LiteralPath $target) {
        Write-Host "Удаляю $target"
        Remove-Item -LiteralPath $target -Recurse -Force
    } else {
        Write-Host "$target нет — пропускаю"
    }
}
Write-Host "Кэши очищены. Чекауты вернутся с первым прогоном, действия распакуются заново."

# --- Запуск ---
if ($NoStart) {
    Write-Host "Раннеры не запущены (-NoStart). Запуск: перечисленные ниже run.cmd." -ForegroundColor Green
} else {
    foreach ($run in $stopped) {
        $dir = Split-Path -Parent $run
        Write-Host "Запускаю раннер: $run"
        Start-Process -FilePath $run -WorkingDirectory $dir -WindowStyle Minimized
        Start-Sleep -Seconds 10
    }
    Write-Host "Раннеры запущены. Проверка: https://github.com/SvZAVCoding/z-ai-runner/settings/actions/runners — все должны стать Idle." -ForegroundColor Green
}

Write-Host ""
Write-Host "Чтобы проблема не повторялась: запускайте каждый раннер из своего каталога установки."
Write-Host "Так регистрирует tools/add-runner.ps1 (O:\z.AI\Projects\_runner-N). Текущие каталоги:"
foreach ($run in $runCmds) { Write-Host "  $run" }
if ($runCmds.Count -gt 1) {
    $same = ($runCmds | ForEach-Object { Split-Path -Parent $_ } | Sort-Object -Unique).Count -eq 1
    if ($same) {
        Write-Host "Все раннеры запущены из ОДНОГО каталога — кэши общие, конфликт повторится." -ForegroundColor Yellow
        Write-Host "Надёжный вариант: закрыть окна раннеров и зарегистрировать каждый своим каталогом (add-runner.ps1)."
    }
}

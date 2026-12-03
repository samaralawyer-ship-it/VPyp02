param(
    [string]$Base = "http://127.0.0.1:8091",
    [switch]$LimitDemo,
    [string]$Client = "demo_user"
)

# Скрипт печатает запрос и ответ — удобно снимать скриншоты и записывать экран.
# Запросы идут через curl.exe (есть в Windows 10/11): HTTP-стек PowerShell 5.1
# переиспользует соединения и может зависать на «полузакрытом» keep-alive.
#
# Запуск:
#   powershell -ExecutionPolicy Bypass -File demo-requests.ps1
#   powershell -ExecutionPolicy Bypass -File demo-requests.ps1 -Base http://85.31.148.202:8091
#   powershell -ExecutionPolicy Bypass -File demo-requests.ps1 -LimitDemo

$ErrorActionPreference = "Stop"
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$Base = $Base.TrimEnd("/")

if (-not (Get-Command curl.exe -ErrorAction SilentlyContinue)) {
    Write-Host "curl.exe не найден. Он входит в Windows 10 1803+ и Windows 11." -ForegroundColor Red
    exit 1
}

$script:TempFiles = @()

function New-TempFile {
    $path = [System.IO.Path]::GetTempFileName()
    $script:TempFiles += $path
    return $path
}

function Step($number, $title) {
    Write-Host ""
    Write-Host ("=" * 78) -ForegroundColor DarkGray
    Write-Host "$number. $title" -ForegroundColor Cyan
    Write-Host ("=" * 78) -ForegroundColor DarkGray
}

function Call-Api {
    param(
        [string]$Method,
        [string]$Path,
        $Body
    )

    $url = "$Base$Path"
    Write-Host "> $Method $url" -ForegroundColor Yellow

    $bodyFile = New-TempFile
    $statusFile = New-TempFile
    $headersFile = New-TempFile

    $arguments = @(
        "--silent", "--show-error",
        "--max-time", "90",
        "--output", $bodyFile,
        "--dump-header", $headersFile,
        "--write-out", "%{http_code}",
        "--request", $Method,
        $url
    )

    if ($Body) {
        $json = $Body | ConvertTo-Json -Compress
        Write-Host "  тело: $json" -ForegroundColor DarkGray
        [System.IO.File]::WriteAllText($bodyFile, $json, (New-Object System.Text.UTF8Encoding($false)))
        $arguments += @("--header", "Content-Type: application/json; charset=utf-8")
        $arguments += @("--data-binary", "@$bodyFile")
    }

    Write-Host "  ...отправка" -ForegroundColor DarkGray
    $status = & curl.exe @arguments

    if ($LASTEXITCODE -ne 0) {
        Write-Host "< НЕТ ОТВЕТА (curl код $LASTEXITCODE)" -ForegroundColor Red
        return
    }

    $status = "$status".Trim()
    $isError = $false
    if ($status -match "^\d+$") { $isError = [int]$status -ge 400 }
    Write-Host "< HTTP $status" -ForegroundColor $(if ($isError) { "Red" } else { "Green" })

    $headText = ""
    if (Test-Path $headersFile) { $headText = [System.IO.File]::ReadAllText($headersFile) }
    $retry = [regex]::Match($headText, "(?im)^retry-after:\s*(.+)$")
    if ($retry.Success) {
        Write-Host "  Retry-After: $($retry.Groups[1].Value.Trim())" -ForegroundColor Magenta
    }

    if (-not (Test-Path $bodyFile)) { return }
    $text = [System.IO.File]::ReadAllText($bodyFile, [System.Text.Encoding]::UTF8)
    if (-not $text) { return }

    try {
        $pretty = $text | ConvertFrom-Json | ConvertTo-Json -Depth 6
        Write-Host $pretty
    }
    catch {
        Write-Host $text
    }
}

try {
    Step 1 "Живость сервиса"
    Call-Api -Method GET -Path "/health"

    Step 2 "Классификация: не могу войти (account)"
    Call-Api -Method POST -Path "/classify" -Body @{ client_id = $Client; message = "Не могу войти в аккаунт, пароль не подходит" }

    Step 3 "Классификация: списание (payment)"
    Call-Api -Method POST -Path "/classify" -Body @{ client_id = $Client; message = "Списали деньги за подписку дважды, разберитесь пожалуйста" }

    Step 4 "Классификация: ошибка на сайте (tech)"
    Call-Api -Method POST -Path "/classify" -Body @{ client_id = $Client; message = "Сайт падает с ошибкой 500 при загрузке страницы" }

    Step 5 "Классификация: возврат (refund, needs_human)"
    Call-Api -Method POST -Path "/classify" -Body @{ client_id = $Client; message = "Хочу вернуть деньги за тур, отмените заказ" }

    Step 6 "Классификация: просьба без проблемы (other)"
    Call-Api -Method POST -Path "/classify" -Body @{ client_id = $Client; message = "Подскажите, как поменять язык интерфейса" }

    Step 7 "История обращений клиента"
    Call-Api -Method GET -Path "/tickets?client_id=$Client&limit=5"

    Step 8 "Одно обращение по номеру"
    Call-Api -Method GET -Path "/tickets/1"

    Step 9 "Статистика"
    Call-Api -Method GET -Path "/stats"

    Step 10 "Валидация: пустое сообщение (ожидаем 400)"
    Call-Api -Method POST -Path "/classify" -Body @{ client_id = $Client; message = "   " }

    Step 11 "Валидация: короткий client_id (ожидаем 400)"
    Call-Api -Method POST -Path "/classify" -Body @{ client_id = "ab"; message = "Не работает вход" }

    Step 12 "Несуществующее обращение (ожидаем 404)"
    Call-Api -Method GET -Path "/tickets/999999"

    if ($LimitDemo) {
        Step 13 "Демонстрация лимита: 4 запроса подряд (ожидаем 429 на четвёртом)"
        Write-Host "Лимит должен быть маленьким: RATE_LIMIT_PER_MINUTE=3 и перезапуск сервиса" -ForegroundColor DarkGray
        for ($i = 1; $i -le 4; $i++) {
            Write-Host ""
            Write-Host "--- запрос $i из 4 ---" -ForegroundColor DarkYellow
            Call-Api -Method POST -Path "/classify" -Body @{ client_id = "limit_demo"; message = "Не приходит смс-код для входа" }
        }

        Step 14 "Статистика после лимита: событие rate_limited"
        Call-Api -Method GET -Path "/stats"
    }

    Write-Host ""
    Write-Host ("=" * 78) -ForegroundColor DarkGray
    Write-Host "Готово. Адрес: $Base | документация: $Base/docs" -ForegroundColor Cyan
    Write-Host ("=" * 78) -ForegroundColor DarkGray
}
finally {
    foreach ($file in $script:TempFiles) {
        if (Test-Path $file) { Remove-Item -LiteralPath $file -Force -ErrorAction SilentlyContinue }
    }
}

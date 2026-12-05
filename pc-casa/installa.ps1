# Prima esecuzione di AVVIA.bat: Python portatile, librerie, browser.
# Nessuna password e nessun invio di file. Scarica solo componenti pubblici.

$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"
try {
    [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
} catch {
}

$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$runtime = Join-Path $root "runtime"
$dest = Join-Path $runtime "python"
$python = Join-Path $dest "python.exe"
$versione = "3.12.10"
New-Item -ItemType Directory -Force -Path $runtime | Out-Null
$env:PYTHONUTF8 = "1"
$env:PYTHONDONTWRITEBYTECODE = "1"
$env:PLAYWRIGHT_BROWSERS_PATH = Join-Path $runtime "browsers"

function Scarica([string]$Url, [string]$Destinazione) {
    $tentativi = 0
    while ($true) {
        $tentativi++
        try {
            Invoke-WebRequest -Uri $Url -OutFile $Destinazione -UseBasicParsing
            return
        } catch {
            if ($tentativi -ge 2) { throw }
            Write-Host "Nuovo tentativo fra qualche secondo..."
            Start-Sleep -Seconds 5
        }
    }
}

function Esegui {
    param([string]$File, [string[]]$Argomenti)
    & $File @Argomenti
    if ($LASTEXITCODE -ne 0) {
        throw "Comando non riuscito (codice $LASTEXITCODE)"
    }
}

try {
    if (-not (Test-Path -LiteralPath $python)) {
        Write-Host "Scarico Python $versione. Attendi, non chiudere la finestra."
        $zip = Join-Path $runtime "python-embed.zip"
        $url = "https://www.python.org/ftp/python/$versione/python-$versione-embed-amd64.zip"
        Scarica $url $zip
        if ((Get-Item -LiteralPath $zip).Length -lt 5000000) {
            throw "Archivio Python incompleto"
        }
        if (Test-Path -LiteralPath $dest) {
            Remove-Item -LiteralPath $dest -Recurse -Force
        }
        New-Item -ItemType Directory -Force -Path $dest | Out-Null
        Expand-Archive -LiteralPath $zip -DestinationPath $dest -Force
        Remove-Item -LiteralPath $zip -Force
    }

    if (-not (Test-Path -LiteralPath $python)) {
        throw "Python portatile non trovato dopo l'estrazione"
    }

    $pth = Get-ChildItem -LiteralPath $dest -Filter "python*._pth" | Select-Object -First 1
    if (-not $pth) { throw "File di configurazione di Python non trovato" }
    $righe = New-Object System.Collections.Generic.List[string]
    foreach ($line in (Get-Content -LiteralPath $pth.FullName)) {
        $testo = $line.Trim()
        if ($testo -eq "#import site" -or $testo -eq "import site" -or $testo -eq "Lib\site-packages") {
            continue
        }
        $righe.Add($line)
    }
    $righe.Add("Lib\site-packages")
    $righe.Add("import site")
    Set-Content -LiteralPath $pth.FullName -Value $righe -Encoding ascii

    & $python -m pip --version 1>$null 2>$null
    if ($LASTEXITCODE -ne 0) {
        Write-Host "Preparo l'installazione dei componenti..."
        $getpip = Join-Path $dest "get-pip.py"
        Scarica "https://bootstrap.pypa.io/get-pip.py" $getpip
        Esegui $python @($getpip, "--no-warn-script-location", "--trusted-host", "pypi.org", "--trusted-host", "files.pythonhosted.org", "--trusted-host", "pypi.python.org")
    }

    Write-Host "Installo i componenti. Puo' richiedere alcuni minuti."
    $richieste = Join-Path $root "requirements.txt"
    Esegui $python @(
        "-m", "pip", "install", "--disable-pip-version-check", "--no-warn-script-location",
        "--trusted-host", "pypi.org", "--trusted-host", "files.pythonhosted.org", "--trusted-host", "pypi.python.org",
        "-r", $richieste
    )

    # Il certificato di Windows: utile a Python portatile, se il pacchetto c'e'.
    & $python -m pip install --disable-pip-version-check --no-warn-script-location --trusted-host pypi.org --trusted-host files.pythonhosted.org --trusted-host pypi.python.org pip-system-certs
    if ($LASTEXITCODE -ne 0) {
        Write-Host "Continuo senza il pacchetto dei certificati di Windows."
    }

    $candidati = @()
    if ($env:ProgramFiles) {
        $candidati += (Join-Path $env:ProgramFiles "Google\Chrome\Application\chrome.exe")
    }
    if (${env:ProgramFiles(x86)}) {
        $candidati += (Join-Path ${env:ProgramFiles(x86)} "Google\Chrome\Application\chrome.exe")
    }
    if ($env:LocalAppData) {
        $candidati += (Join-Path $env:LocalAppData "Google\Chrome\Application\chrome.exe")
    }
    $chrome = $candidati | Where-Object { $_ -and (Test-Path -LiteralPath $_) } | Select-Object -First 1
    if ($chrome) {
        Write-Host "Chrome trovato sul computer."
    } else {
        Write-Host "Chrome non trovato: scarico un browser di riserva. Puo' richiedere alcuni minuti."
        Esegui $python @("-m", "playwright", "install", "chromium")
    }

    Esegui $python @("-c", "import playwright; from zoneinfo import ZoneInfo; ZoneInfo('Europe/Rome'); print('componenti ok')")
    Write-Host "Installazione conclusa."
    exit 0
} catch {
    Write-Host "ERRORE: $($_.Exception.Message)"
    exit 1
}

param(
    [string]$Worklist = "",
    [switch]$Console,
    [switch]$SelfTest
)

$ErrorActionPreference = "Stop"

$studio = Join-Path $PSScriptRoot "tools\texture_upscale_studio.py"
$requirements = Join-Path $PSScriptRoot "requirements-hd-textures.txt"
$venvDir = Join-Path $PSScriptRoot ".tools\hd-texture-venv"
$venvPython = Join-Path $venvDir "Scripts\python.exe"
$venvPythonw = Join-Path $venvDir "Scripts\pythonw.exe"

foreach ($required in @($studio, $requirements)) {
    if (-not (Test-Path -LiteralPath $required -PathType Leaf)) {
        throw "Required Texture Upscale Studio file was not found: $required"
    }
}

function Find-SupportedPython {
    $candidates = @(
        "C:\Program Files\Python310\python.exe",
        (Join-Path $env:LOCALAPPDATA "Python\pythoncore-3.14-64\python.exe"),
        (Join-Path $env:LOCALAPPDATA "Programs\Python\Python314\python.exe"),
        (Join-Path $env:LOCALAPPDATA "Programs\Python\Python313\python.exe"),
        (Join-Path $env:LOCALAPPDATA "Programs\Python\Python312\python.exe"),
        (Join-Path $env:LOCALAPPDATA "Programs\Python\Python311\python.exe"),
        (Join-Path $env:LOCALAPPDATA "Programs\Python\Python310\python.exe")
    )
    foreach ($candidate in $candidates) {
        if (Test-Path -LiteralPath $candidate -PathType Leaf) {
            return $candidate
        }
    }
    throw "Python 3.10 or newer is required for Texture Upscale Studio."
}

if (-not (Test-Path -LiteralPath $venvPython -PathType Leaf)) {
    $bootstrapPython = Find-SupportedPython
    Write-Host "Creating the repo-local texture tools environment..."
    & $bootstrapPython -m venv $venvDir
    if ($LASTEXITCODE -ne 0) {
        throw "Failed to create the texture tools environment."
    }
}

$pillowReady = & $venvPython -c "import PIL; print(PIL.__version__)" 2>$null
if ($LASTEXITCODE -ne 0 -or $pillowReady -ne "12.3.0") {
    Write-Host "Installing the pinned image dependency..."
    & $venvPython -m pip install --disable-pip-version-check --only-binary=:all: -r $requirements
    if ($LASTEXITCODE -ne 0) {
        throw "Failed to install the Texture Upscale Studio dependency."
    }
}

$arguments = @($studio)
if (-not [string]::IsNullOrWhiteSpace($Worklist)) {
    if (-not (Test-Path -LiteralPath $Worklist -PathType Leaf)) {
        throw "Texture worklist was not found: $Worklist"
    }
    $arguments += @("--worklist", [IO.Path]::GetFullPath($Worklist))
}
if ($SelfTest) {
    $arguments += "--self-test"
}

if ($Console -or $SelfTest) {
    & $venvPython @arguments
    if ($LASTEXITCODE -ne 0) {
        throw "Texture Upscale Studio exited with code $LASTEXITCODE."
    }
    exit 0
}

if (-not (Test-Path -LiteralPath $venvPythonw -PathType Leaf)) {
    throw "The GUI Python executable was not found: $venvPythonw"
}

function Quote-ProcessArgument([string]$Value) {
    return '"' + $Value.Replace('"', '\"') + '"'
}

$quotedArguments = $arguments | ForEach-Object { Quote-ProcessArgument ([string]$_) }
Start-Process -FilePath $venvPythonw -ArgumentList $quotedArguments | Out-Null

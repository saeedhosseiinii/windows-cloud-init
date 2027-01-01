<#
.SYNOPSIS
Builds the MSI of windows-cloud-init from this checkout.

.DESCRIPTION
Needs Windows and the C++ build tools of Visual Studio, because PyMI has no
binary package for this Python version. Python and WiX are downloaded and
their checksums are verified. Nothing is installed on the build machine.

.EXAMPLE
.\Build.ps1 -Version 1.3.0
#>
param(
    [Parameter(Mandatory = $true)]
    [ValidatePattern('^\d+\.\d+\.\d+((a|b|rc)\d+)?$')]
    [string]$Version,
    [string]$PythonUrl = "https://www.python.org/ftp/python/3.15.3/python-3.15.3-amd64.zip",
    [string]$PythonSha256 = "dbc2e800084e725942726e67cc8d9e65574b3c8287f3f09bb89429a8ac284307",
    [string]$WixUrl = "https://github.com/wixtoolset/wix3/releases/download/wix3141rtm/wix314-binaries.zip",
    [string]$WixSha256 = "6ac824e1642d6f7277d0ed7ea09411a508f6116ba6fae0aa5f2c7daa2ff43d31"
)

$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12

$source = Split-Path -Parent $PSScriptRoot
$build = Join-Path $PSScriptRoot "build"
$downloads = Join-Path $build "downloads"
$python = Join-Path $build "Python"
$wix = Join-Path $build "wix"
$actions = Join-Path $build "Actions"
$objects = Join-Path $build "obj"
$msi = Join-Path $build "windows-cloud-init-$Version-x64.msi"

function Invoke-Tool([string]$Path, [string[]]$Arguments) {
    & $Path @Arguments
    if ($LASTEXITCODE) {
        throw "$Path failed with exit code $LASTEXITCODE"
    }
}

function Get-VerifiedFile([string]$Url, [string]$Sha256) {
    $path = Join-Path $downloads ([IO.Path]::GetFileName($Url))
    if (!(Test-Path $path)) {
        (New-Object Net.WebClient).DownloadFile($Url, $path)
    }
    $actual = (Get-FileHash -Algorithm SHA256 $path).Hash
    if ($actual -ne $Sha256) {
        Remove-Item $path
        throw "Wrong checksum for ${Url}: $actual"
    }
    return $path
}

New-Item -ItemType Directory -Force $downloads | Out-Null
$python, $wix, $actions, $objects, $msi | Where-Object { Test-Path $_ } |
    ForEach-Object { Remove-Item -Recurse -Force $_ }
New-Item -ItemType Directory $actions, $objects | Out-Null

Expand-Archive (Get-VerifiedFile $PythonUrl $PythonSha256) $python
Expand-Archive (Get-VerifiedFile $WixUrl $WixSha256) $wix

# The service needs no user interface and no Python manual.
"Doc", "DLLs\_tkinter.pyd", "DLLs\tcl*.dll", "DLLs\tk*.dll", "tcl", "Lib\tkinter", "Lib\idlelib", "Lib\turtledemo" |
    ForEach-Object { Join-Path $python $_ } | Where-Object { Test-Path $_ } |
    ForEach-Object { Remove-Item -Recurse -Force $_ }

$pythonExe = Join-Path $python "python.exe"
$env:PYTHONNOUSERSITE = "1"
$env:PIP_DISABLE_PIP_VERSION_CHECK = "1"
$buildConstraints = Join-Path $PSScriptRoot "build-constraints.txt"
Invoke-Tool $pythonExe @("-m", "pip", "install", "--no-warn-script-location",
    "--build-constraint", $buildConstraints, "-c", (Join-Path $source "upper-constraints.txt"), "-r", (Join-Path $source "requirements.txt"))
# Only for this step, because PyMI is built with pbr too and would get this version.
$env:PBR_VERSION = $Version
Invoke-Tool $pythonExe @("-m", "pip", "install", "--no-warn-script-location",
    "--build-constraint", $buildConstraints, "--no-deps", $source)
$env:PBR_VERSION = $null
Invoke-Tool $pythonExe @("-m", "pip", "check")

$installed = & $pythonExe -c "from importlib import metadata; print(metadata.version('cloudbase-init'))"
if ($LASTEXITCODE -or $installed -ne $Version) {
    throw "The installed version is '$installed', not '$Version'"
}

# comtypes writes this file when it is used for the first time. After a power
# cut in that moment the file is damaged, and the disk plugins fail from then on.
$comtypesGen = Join-Path $python "Lib\site-packages\comtypes\gen"
New-Item -ItemType Directory -Force $comtypesGen | Out-Null
[IO.File]::WriteAllText((Join-Path $comtypesGen "__init__.py"), "# Package for generated files.`n")

Get-ChildItem $python -Recurse -Directory -Filter "__pycache__" | Remove-Item -Recurse -Force

# A custom action is one file, so the shared functions are put in front of it.
$common = Get-Content -Raw (Join-Path $PSScriptRoot "Actions\Common.js")
Get-ChildItem (Join-Path $PSScriptRoot "Actions\*.js") -Exclude "Common.js" | ForEach-Object {
    [IO.File]::WriteAllText((Join-Path $actions $_.Name), $common + (Get-Content -Raw $_.FullName))
}

Push-Location $PSScriptRoot
try {
    $heat = Join-Path $wix "heat.exe"
    $heatOptions = @("-nologo", "-gg", "-scom", "-sreg", "-ke")
    Invoke-Tool $heat (@("dir", $python, "-dr", "INSTALLDIR", "-cg", "PythonComponentGroup",
        "-var", "var.PythonSourcePath", "-out", "$objects\Python_tmp.wxs") + $heatOptions)
    $carbon = Join-Path $PSScriptRoot "Carbon"
    Invoke-Tool $heat (@("dir", $carbon, "-dr", "PowershellModules", "-cg", "CarbonComponentGroup",
        "-var", "var.CarbonSourcePath", "-t", "Carbon.xslt", "-out", "$objects\Carbon.wxs") + $heatOptions)

    $xslt = New-Object Xml.Xsl.XslCompiledTransform
    $xslt.Load((Join-Path $PSScriptRoot "Python.xslt"))
    $xsltArguments = New-Object Xml.Xsl.XsltArgumentList
    $xsltArguments.AddParam("platform", "", "x64")
    $writer = [Xml.XmlWriter]::Create("$objects\Python.wxs", $xslt.OutputSettings)
    try {
        $xslt.Transform("$objects\Python_tmp.wxs", $xsltArguments, $writer)
    } finally {
        $writer.Close()
    }

    # Windows Installer compares only three numbers, so all the pre-releases of
    # a version are equal for it. Product.wxs allows an upgrade between them.
    $msiVersion = ($Version -replace '(a|b|rc)\d+$', '') + ".0"
    $sources = @("Product.wxs", "CustomActions.wxs", "UI.wxs", "$objects\Python.wxs", "$objects\Carbon.wxs") +
        (Get-ChildItem "Dialogs\*.wxs" | ForEach-Object { $_.FullName })
    Invoke-Tool (Join-Path $wix "candle.exe") (@("-nologo", "-arch", "x64", "-ext", "WixUtilExtension", "-ext", "WixUIExtension",
        "-dPlatform=x64", "-dVersion=$msiVersion", "-dVersionStr=$Version", "-dPythonSourcePath=$python",
        "-dCarbonSourcePath=$carbon", "-dActionsPath=$actions", "-out", "$objects\\") + $sources)
    Invoke-Tool (Join-Path $wix "light.exe") @("-nologo", "-ext", "WixUtilExtension", "-ext", "WixUIExtension",
        "-cultures:en-us", "-spdb", "-out", $msi, "$objects\*.wixobj")
} finally {
    Pop-Location
}

Write-Output "$msi"
Write-Output "SHA256 $((Get-FileHash -Algorithm SHA256 $msi).Hash)"

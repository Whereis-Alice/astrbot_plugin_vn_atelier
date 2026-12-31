# Use a local copy of Playnite's SDK. No runtime assemblies are redistributed.
param(
    [Parameter(Mandatory)][string]$Playnite,
    [Parameter(Mandatory)][string]$Output,
    [string]$References
)
$ErrorActionPreference = 'Stop'
if (-not $References) {
    $References = Get-ChildItem -Directory -LiteralPath (Join-Path ${env:ProgramFiles(x86)} 'Reference Assemblies\Microsoft\Framework\.NETFramework') |
        Where-Object { $_.Name -match '^v4\.[78]' } | Sort-Object -Descending Name |
        Select-Object -ExpandProperty FullName -First 1
}
if (-not $References) { throw 'Install .NET Framework 4.7 or 4.8 targeting pack.' }
$version = (Select-String -LiteralPath "$PSScriptRoot\extension.yaml" -Pattern '^Version: (.+)$').Matches[0].Groups[1].Value
$sdk = (dotnet --list-sdks | Select-Object -Last 1)
if ($sdk -notmatch '^(\S+) \[(.*)\]$') { throw 'Install the .NET SDK first.' }
$csc = Join-Path $Matches[2] "$($Matches[1])\Roslyn\bincore\csc.dll"
$asset = Join-Path $PSScriptRoot 'Platform.jpg'
$stage = Join-Path $Output 'GalAtelier'
[void][System.IO.Directory]::CreateDirectory($stage)
$assemblies = 'mscorlib','System','System.Core','System.Xaml','WindowsBase','PresentationCore','PresentationFramework','System.Net.Http','System.Web.Extensions','System.Security','System.Xml','System.Runtime.Serialization'
$refs = @($assemblies | ForEach-Object { "/reference:$References\$_.dll" })
$refs += "/reference:$Playnite\Playnite.SDK.dll"
$src = Get-ChildItem -LiteralPath $PSScriptRoot -Filter '*.cs' -File | Select-Object -ExpandProperty FullName
dotnet $csc /nologo /nostdlib+ /deterministic+ /optimize+ /langversion:latest /target:library "/resource:$asset,GalAtelier.Platform.jpg" "/out:$stage\GalAtelier.dll" @refs @src
if ($LASTEXITCODE) { throw 'Compilation failed.' }
Copy-Item -LiteralPath "$PSScriptRoot\extension.yaml" -Destination $stage
Copy-Item -LiteralPath "$PSScriptRoot\..\..\logo.png" -Destination "$stage\icon.png"
$files = @('GalAtelier.dll','extension.yaml','icon.png' | ForEach-Object { Join-Path $stage $_ })
$archive = Join-Path $Output "GalAtelier-$version"
Compress-Archive -LiteralPath $files -DestinationPath "$archive.zip" -Force
Copy-Item -LiteralPath "$archive.zip" -Destination "$archive.pext"
Get-FileHash -Algorithm SHA256 -LiteralPath "$archive.pext"

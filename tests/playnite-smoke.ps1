# Windows PowerShell on .NET Framework. Uses only an in-memory SDK Game.
param(
    [Parameter(Mandatory)][string]$Playnite,
    [Parameter(Mandatory)][string]$Package
)
$ErrorActionPreference = 'Stop'
$playnitePath = (Resolve-Path -LiteralPath $Playnite).Path
[void][Reflection.Assembly]::LoadFrom("$playnitePath\Playnite.SDK.dll")
$assembly = [Reflection.Assembly]::LoadFrom((Resolve-Path -LiteralPath "$Package\GalAtelier.dll").Path)
function Assert-AtelierCondition([bool]$ok, [string]$name) {
    if (-not $ok) { throw "Failed check: $name" }
}
$optionType = $assembly.GetType("GalAtelier.Options", $true)
$workType = $assembly.GetType("GalAtelier.Work", $true)
$bridgeType = $assembly.GetType("GalAtelier.Bridge", $true)
$cfg = [Activator]::CreateInstance($optionType)
$game = New-Object Playnite.SDK.Models.Game
$game.Id = [guid]::NewGuid()
$game.Name = 'Summer at the station'
$game.Playtime = 8220
$game.PlayCount = 7
$game.LastActivity = [datetime]::Now.AddDays(-1)
$game.InstallDirectory = 'never-sent'
$game.GameId = 'never-sent'
$game.Links = New-Object 'System.Collections.ObjectModel.ObservableCollection[Playnite.SDK.Models.Link]'
$game.Links.Add([Playnite.SDK.Models.Link]::new('VNDB','https://vndb.org/v4'))
$game.Links.Add([Playnite.SDK.Models.Link]::new('Bangumi','https://bgm.tv/subject/13'))
$entry = $workType::Export($game, $cfg)
Assert-AtelierCondition ($entry.vndb -eq 'v4' -and $entry.bgm -eq 'b13') 'explicit catalogue links'
Assert-AtelierCondition ($entry.plays -eq 7 -and $entry.seconds -eq 8220 -and $entry.last -gt 0) 'counters'
$json = $bridgeType::Json().Serialize($entry)
Assert-AtelierCondition (-not ($json.Contains('never-sent') -or $json.Contains('https:'))) 'local fields excluded'
Assert-AtelierCondition (((($json | ConvertFrom-Json).PSObject.Properties.Name | Sort-Object) -join ',') -eq 'bgm,completion,id,last,plays,seconds,title,vndb') 'export allowlist'
$game.Hidden = $true
Assert-AtelierCondition ($null -eq $workType::Export($game,$cfg)) 'hidden'
$cfg.Choose($entry.id, 1)
Assert-AtelierCondition ($null -ne $workType::Export($game,$cfg)) 'manual opt-in'
$cfg.Choose($entry.id, -1)
$game.Hidden = $false
Assert-AtelierCondition ($null -eq $workType::Export($game,$cfg)) 'explicit opt-out'
$cfg.Choose($entry.id, 0)
$game.Links.Add([Playnite.SDK.Models.Link]::new('alt','https://vndb.org/v12'))
Assert-AtelierCondition ($workType::Export($game,$cfg).vndb -eq '') 'ambiguous links'
$cfg.Matches[$entry.id] = 'v12'
Assert-AtelierCondition ($workType::Export($game,$cfg).vndb -eq 'v12') 'manual catalogue override'
Assert-AtelierCondition (-not $optionType::ValidUrl('http://example.invalid/gal-atelier/sync')) 'HTTPS required'
Assert-AtelierCondition (-not $optionType::ValidUrl('https://example.invalid/gal-atelier/sync?private=true')) 'no query'
$token = [guid]::NewGuid().ToString('N')
$cfg.ProtectedToken = $optionType::Protect($token)
Assert-AtelierCondition ($cfg.Token() -eq $token -and -not $bridgeType::Json().Serialize($cfg).Contains($token)) 'Windows DPAPI'
$rt = ($bridgeType::Json()).DeserializeObject(($bridgeType::Json()).Serialize($cfg))
Assert-AtelierCondition ($rt['ProtectedToken'] -eq $cfg.ProtectedToken) 'configuration persistence'
Assert-AtelierCondition ([GalAtelier.GalAtelierPlugin].Assembly.GetManifestResourceNames() -contains 'GalAtelier.Platform.jpg') 'header artwork'
Write-Output 'Playnite SDK smoke checks passed.'

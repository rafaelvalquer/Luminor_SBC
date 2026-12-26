param(
    [Parameter(Mandatory)] [string] $OutputDirectory,
    [string] $Revision = 'HEAD',
    [string] $WslDistribution
)

$ErrorActionPreference = 'Stop'
$repo = (Resolve-Path (Join-Path $PSScriptRoot '../..')).Path

function Invoke-Checked {
    param([string] $Program, [string[]] $Arguments)
    & $Program @Arguments
    if ($LASTEXITCODE -ne 0) { throw "$Program terminou com código $LASTEXITCODE" }
}

$commit = Invoke-Checked git @('-C', $repo, 'rev-parse', '--verify', '--end-of-options', "$Revision^{commit}")
$outputPath = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($OutputDirectory)
New-Item -ItemType Directory -Path $outputPath | Out-Null
$archive = Join-Path $outputPath "luminor-alpha-$commit.tar.gz"
$work = Join-Path $outputPath 'build'
$source = Join-Path $work 'source'
$release = Join-Path $work 'release'
foreach ($directory in $source, $release) {
    New-Item -ItemType Directory -Path $directory -Force | Out-Null
}

$snapshot = Join-Path $work 'source.tar'
Invoke-Checked git @('-C', $repo, 'archive', '-o', $snapshot, $commit, 'go.mod', 'go.sum', 'apps', 'internal', 'database/migrations', 'engines/opensips', 'installer/opensips-runtime.sh', 'infrastructure/systemd/luminor-sbc-agent.service', 'infrastructure/systemd/luminor-sbc-api.service', 'infrastructure/systemd/luminor-sbc-deploy.service', 'infrastructure/systemd/luminor-sbc-deploy-recover@.service')
Invoke-Checked tar.exe @('-xf', $snapshot, '-C', $source)

Push-Location (Join-Path $source 'apps/web-console')
try {
    Invoke-Checked npm.cmd @('ci', '--no-audit', '--no-fund')
    Invoke-Checked npm.cmd @('run', 'build')
    $consoleSbom = Invoke-Checked npm.cmd @('sbom', '--sbom-format=cyclonedx', '--omit=dev')
    New-Item -ItemType Directory -Path (Join-Path $release 'sbom') | Out-Null
    [IO.File]::WriteAllText((Join-Path $release 'sbom/console-npm.cdx.json'), ($consoleSbom -join "`n") + "`n")
} finally {
    Pop-Location
}

$bin = Join-Path $release 'bin'
foreach ($directory in 'bin', 'web', 'migrations', 'opensips', 'fixtures', 'units') {
    New-Item -ItemType Directory -Path (Join-Path $release $directory) | Out-Null
}
$buildGo = @'
cd "$1"
export CGO_ENABLED=0 GOOS=linux GOARCH=amd64 GOBIN="$2" GOTOOLCHAIN=local
test "$(go env GOVERSION)" = go1.26.12 || { echo 'Go 1.26.12 is required' >&2; exit 1; }
for name in admin-bootstrap config-deploy management-api node-agent; do
    go build -trimpath -o "$GOBIN/luminor-$name" "./apps/$name"
done
go build -trimpath -o "$GOBIN/luminorctl" ./apps/luminorctl
go install -trimpath -tags 'no_clickhouse no_mssql no_mysql no_sqlite3 no_ydb no_vertica no_libsql' github.com/pressly/goose/v3/cmd/goose@v3.30.2
'@
$buildGo = $buildGo -replace "`r", ''
if ($WslDistribution) {
    $wsl = @('-d', $WslDistribution, '--exec')
    $linuxSource = Invoke-Checked wsl.exe ($wsl + @('wslpath', '-a', $source))
    $linuxBin = Invoke-Checked wsl.exe ($wsl + @('wslpath', '-a', $bin))
    Invoke-Checked wsl.exe ($wsl + @('/bin/sh', '-ec', $buildGo, 'build-alpha-go', $linuxSource, $linuxBin))
} else {
    Invoke-Checked docker.exe @('run', '--rm', '--platform', 'linux/amd64', '-v', "${source}:/src:ro", '-v', "${bin}:/out", '-v', 'luminor-go-modules-1-26:/go/pkg/mod', 'golang:1.26.12-alpine', 'sh', '-ec', $buildGo, 'build-alpha-go', '/src', '/out')
}

Copy-Item "$source/apps/web-console/dist/*" "$release/web" -Recurse
Copy-Item "$source/database/migrations/*.sql" "$release/migrations"
Copy-Item "$source/engines/opensips/*.py" "$release/opensips"
Copy-Item "$source/installer/opensips-runtime.sh" "$release/opensips"
Copy-Item "$source/engines/opensips/templates" "$release/opensips" -Recurse
Copy-Item "$source/engines/opensips/templates/p1-trunks.example.json" "$release/fixtures"
Copy-Item "$source/infrastructure/systemd/luminor-sbc-agent.service", "$source/infrastructure/systemd/luminor-sbc-api.service", "$source/infrastructure/systemd/luminor-sbc-deploy.service", "$source/infrastructure/systemd/luminor-sbc-deploy-recover@.service" "$release/units"
[IO.File]::WriteAllText("$release/COMMIT", "$commit`n")
$entries = Get-ChildItem -LiteralPath $release -File -Recurse | Sort-Object FullName | ForEach-Object {
    $relative = [IO.Path]::GetRelativePath($release, $_.FullName).Replace('\', '/')
    $digest = (Get-FileHash -LiteralPath $_.FullName -Algorithm SHA256).Hash.ToLowerInvariant()
    "$digest  $relative"
}
[IO.File]::WriteAllText("$release/SHA256SUMS", ($entries -join "`n") + "`n")
Invoke-Checked tar.exe @('-czf', $archive, '-C', $release, '.')
Get-FileHash -LiteralPath $archive -Algorithm SHA256 | Select-Object Hash, Path

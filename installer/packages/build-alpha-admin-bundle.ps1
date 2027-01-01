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
$units = @('luminor-sbc-agent.service', 'luminor-sbc-api.service', 'luminor-sbc-deploy.service', 'luminor-sbc-deploy-recover@.service')
$consoleV2 = git -C $repo ls-tree --name-only $commit -- apps/web-console/console-v2
if ($LASTEXITCODE -ne 0) { throw 'Falha ao inspecionar a revisão do console' }
$packetCapture = git -C $repo ls-tree --name-only $commit -- apps/packet-capture
if ($LASTEXITCODE -ne 0) { throw 'Falha ao inspecionar o executor de captura' }
if ($packetCapture) { $units += 'luminor-packet-capture.service' }
$registrantAdmin = git -C $repo ls-tree --name-only $commit -- installer/registrant-admin.py
if ($LASTEXITCODE -ne 0) { throw 'Falha ao inspecionar o broker REGISTER' }
$registrantTransitionFiles = @(
    @{ source = 'installer/registrant-preflight-existing.py'; target = 'preflight-existing.py' },
    @{ source = 'installer/registrant-activate-existing.py'; target = 'activate-existing.py' }
) | Where-Object {
    $entry = git -C $repo ls-tree --name-only $commit -- $_.source
    if ($LASTEXITCODE -ne 0) { throw 'Falha ao inspecionar a transição do REGISTER' }
    $entry
}
$externalWebRepair = git -C $repo ls-tree --name-only $commit -- installer/repair-external-web-boot.sh
if ($LASTEXITCODE -ne 0) { throw 'Falha ao inspecionar o reparo do HTTPS legado' }
$networkAdmin = git -C $repo ls-tree --name-only $commit -- apps/network-admin
if ($LASTEXITCODE -ne 0) { throw 'Falha ao inspecionar o executor de rede' }
$sourcePaths = @('go.mod', 'go.sum', 'apps', 'internal', 'database', 'engines/opensips', 'installer/opensips-runtime.sh')
$sourcePaths += 'docs/development/cli-v2/banner/99-luminor-banner.sh', 'docs/development/cli-v2/banner/banner.conf.example'
$firstAccess = git -C $repo ls-tree --name-only $commit -- installer/first-access-https-v2
if ($LASTEXITCODE -ne 0) { throw 'Falha ao inspecionar o primeiro acesso' }
if ($firstAccess) {
    $sourcePaths += 'installer/first-access-https-v2', 'installer/upgrade-alpha.sh', 'lab/install-alpha-console.sh'
}
$sourcePaths += $units | ForEach-Object { "infrastructure/systemd/$_" }
if ($registrantAdmin) { $sourcePaths += 'installer/registrant-admin.py', 'installer/registrant.py', 'installer/install-registrant-admin.sh', 'infrastructure/systemd/luminor-registrant-admin.service' }
if ($registrantTransitionFiles) { $sourcePaths += $registrantTransitionFiles.source }
if ($externalWebRepair) { $sourcePaths += 'installer/repair-external-web-boot.sh' }
if ($packetCapture) { $sourcePaths += 'infrastructure/sysusers/luminor-packet-capture.conf' }
if ($networkAdmin) { $sourcePaths += 'infrastructure/systemd/luminor-network-admin.service', 'installer/install-network-admin.sh' }
Invoke-Checked git (@('-C', $repo, 'archive', '-o', $snapshot, $commit) + $sourcePaths)
Invoke-Checked tar.exe @('-xf', $snapshot, '-C', $source)

Push-Location (Join-Path $source 'apps/web-console')
try {
    Invoke-Checked npm.cmd @('ci', '--no-audit', '--no-fund')
    Invoke-Checked npm.cmd @('run', 'build')
    if ($consoleV2) {
        Invoke-Checked npm.cmd @('exec', '--', 'tsc', '-p', 'console-v2/tsconfig.json')
        Invoke-Checked npm.cmd @('exec', '--', 'vite', 'build', '--config', 'console-v2/vite.config.js')
    }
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
go build -mod=readonly -trimpath -buildvcs=false -ldflags '-s -w -X main.version=0.1.0-unified-rc' -o "$GOBIN/luminorctl" ./apps/luminorctl
if [ -d apps/packet-capture ]; then
    go build -mod=readonly -trimpath -o "$GOBIN/luminor-packet-capture" ./apps/packet-capture
fi
if [ -d apps/network-admin ]; then
    go build -mod=readonly -trimpath -o "$GOBIN/luminor-network-admin" ./apps/network-admin
fi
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
if ($consoleV2) {
    New-Item -ItemType Directory -Path "$release/web-console-v2" | Out-Null
    Copy-Item "$source/apps/web-console/console-v2/dist/*" "$release/web-console-v2" -Recurse
    [IO.File]::WriteAllText("$release/frontend.env", "LUMINOR_SBC_WEB_ROOT=/opt/luminor/sbc/alpha/current/web-console-v2`n")
}
$bannerSource = Join-Path $source 'docs/development/cli-v2/banner'
$banner = New-Item -ItemType Directory -Path (Join-Path $release 'login-banner')
foreach ($name in '99-luminor-banner.sh', 'banner.conf.example') {
    $content = [IO.File]::ReadAllText((Join-Path $bannerSource $name)) -replace "`r`n", "`n"
    $targetName = $name -replace '\.example$', ''
    [IO.File]::WriteAllText((Join-Path $banner.FullName $targetName), $content)
}
if ($firstAccess) {
    $helpers = New-Item -ItemType Directory -Path (Join-Path $release 'installer')
    foreach ($helper in 'installer/first-access-https-v2', 'installer/upgrade-alpha.sh', 'lab/install-alpha-console.sh') {
        $content = [IO.File]::ReadAllText((Join-Path $source $helper)) -replace "`r`n", "`n"
        [IO.File]::WriteAllText((Join-Path $helpers.FullName (Split-Path $helper -Leaf)), $content)
    }
}
if ($externalWebRepair) {
    $helperDirectory = Join-Path $release 'installer'
    New-Item -ItemType Directory -Force -Path $helperDirectory | Out-Null
    $content = [IO.File]::ReadAllText("$source/installer/repair-external-web-boot.sh") -replace "`r`n", "`n"
    [IO.File]::WriteAllText((Join-Path $helperDirectory 'repair-external-web-boot.sh'), $content)
}
Copy-Item "$source/database/migrations/*.sql" "$release/migrations"
if (Test-Path -LiteralPath "$source/database/migrate-alpha.sh" -PathType Leaf) {
    Copy-Item "$source/database/migrate-alpha.sh" "$release/migrate-alpha.sh"
}
Copy-Item "$source/engines/opensips/*.py" "$release/opensips"
Copy-Item "$source/installer/opensips-runtime.sh" "$release/opensips"
Copy-Item "$source/engines/opensips/templates" "$release/opensips" -Recurse
Copy-Item "$source/engines/opensips/templates/p1-trunks.example.json" "$release/fixtures"
foreach ($unit in $units) {
    Copy-Item "$source/infrastructure/systemd/$unit" "$release/units"
}
if ($packetCapture) {
    New-Item -ItemType Directory -Path "$release/sysusers" | Out-Null
    Copy-Item "$source/infrastructure/sysusers/luminor-packet-capture.conf" "$release/sysusers/"
}
if ($networkAdmin) {
    New-Item -ItemType Directory -Path "$release/network-admin" | Out-Null
    Copy-Item "$source/infrastructure/systemd/luminor-network-admin.service" "$release/network-admin/"
    $networkInstaller = [IO.File]::ReadAllText("$source/installer/install-network-admin.sh") -replace "`r`n", "`n"
    [IO.File]::WriteAllText("$release/network-admin/install.sh", $networkInstaller)
}
if ($registrantAdmin) {
    $directory = New-Item -ItemType Directory -Path (Join-Path $release 'registrant-admin')
    foreach ($file in @(
        @{ source = 'installer/registrant-admin.py'; target = 'broker.py' },
        @{ source = 'installer/registrant.py'; target = 'registrant.py' },
        @{ source = 'installer/install-registrant-admin.sh'; target = 'install.sh' },
        @{ source = 'infrastructure/systemd/luminor-registrant-admin.service'; target = 'luminor-registrant-admin.service' }
    ) + @($registrantTransitionFiles)) {
        $content = [IO.File]::ReadAllText((Join-Path $source $file.source)) -replace "`r`n", "`n"
        [IO.File]::WriteAllText((Join-Path $directory.FullName $file.target), $content)
    }
}
[IO.File]::WriteAllText("$release/COMMIT", "$commit`n")
$entries = Get-ChildItem -LiteralPath $release -File -Recurse | Sort-Object FullName | ForEach-Object {
    $relative = [IO.Path]::GetRelativePath($release, $_.FullName).Replace('\', '/')
    $digest = (Get-FileHash -LiteralPath $_.FullName -Algorithm SHA256).Hash.ToLowerInvariant()
    "$digest  $relative"
}
[IO.File]::WriteAllText("$release/SHA256SUMS", ($entries -join "`n") + "`n")
$packLinux = @'
set -eu
umask 077
stage=$(mktemp -d)
trap 'rm -rf -- "$stage"' EXIT
cp -R "$1/." "$stage/"
find "$stage" -type d -exec chmod 0755 {} +
find "$stage" -type f -exec chmod 0644 {} +
chmod 0755 "$stage"/bin/* "$stage"/opensips/*.py "$stage"/opensips/opensips-runtime.sh
if [ -f "$stage/migrate-alpha.sh" ]; then
    chmod 0755 "$stage/migrate-alpha.sh"
fi
tar -czf "$2" -C "$stage" .
'@
$packLinux = $packLinux -replace "`r", ''
if ($WslDistribution) {
    $linuxRelease = Invoke-Checked wsl.exe ($wsl + @('wslpath', '-a', $release))
    $linuxArchive = Invoke-Checked wsl.exe ($wsl + @('wslpath', '-a', $archive))
    Invoke-Checked wsl.exe ($wsl + @('/bin/sh', '-ec', $packLinux, 'pack-alpha-linux', $linuxRelease, $linuxArchive))
} else {
    $archiveName = [IO.Path]::GetFileName($archive)
    Invoke-Checked docker.exe @('run', '--rm', '--platform', 'linux/amd64', '-v', "${outputPath}:/output", 'golang:1.26.12-alpine', 'sh', '-ec', $packLinux, 'pack-alpha-linux', '/output/build/release', "/output/$archiveName")
}
Get-FileHash -LiteralPath $archive -Algorithm SHA256 | Select-Object Hash, Path

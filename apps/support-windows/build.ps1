param(
    [switch]$CompileOnly,
    [string]$SigningThumbprint,
    [string]$TimestampUrl,
    [string]$AuthorityCertificate,
    [string]$InnoCompiler = "ISCC.exe",
    [string]$SignTool = "signtool.exe"
)

$ErrorActionPreference = "Stop"
if (-not $CompileOnly -and ($SigningThumbprint -notmatch '^[A-Fa-f0-9]{40}$' -or $TimestampUrl -notmatch '^https://[^\s"]+$')) {
    throw "Informe a impressão digital do certificado de assinatura e uma URL HTTPS de timestamp."
}

$dist = Join-Path $PSScriptRoot 'dist'
[System.IO.Directory]::CreateDirectory($dist) | Out-Null
$exe = Join-Path $dist 'Luminor-Suporte.exe'
$csc = Join-Path $env:WINDIR 'Microsoft.NET\Framework64\v4.0.30319\csc.exe'
& $csc /nologo /target:winexe /optimize+ /codepage:65001 "/out:$exe" (Join-Path $PSScriptRoot 'SupportTool.cs')
if ($LASTEXITCODE -ne 0) { throw "Falha ao compilar a ferramenta Windows." }
if ($CompileOnly) { return }

$authority = (Resolve-Path -LiteralPath $AuthorityCertificate).Path
$certificate = [System.Security.Cryptography.X509Certificates.X509Certificate2]::new($authority)
$der = Join-Path $dist "authority.cer"
[IO.File]::WriteAllBytes($der, $certificate.RawData)
$certificate.Dispose()
$signer = (Get-Command $SignTool -ErrorAction Stop).Source
function Confirm-ReleaseSignature([string]$Path) {
    & $signer verify /pa /tw $Path
    if ($LASTEXITCODE -ne 0) { throw "Falha ao verificar a assinatura e o timestamp de $Path." }
    $signature = Get-AuthenticodeSignature -LiteralPath $Path
    if ($signature.Status -ne 'Valid' -or
        $signature.SignerCertificate.Thumbprint -ne $SigningThumbprint -or
        -not $signature.TimeStamperCertificate) {
        throw "O arquivo não está assinado com o certificado e o timestamp de distribuição esperados: $Path."
    }
}

& $signer sign /sha1 $SigningThumbprint /fd SHA256 /tr $TimestampUrl /td SHA256 $exe
if ($LASTEXITCODE -ne 0) { throw "Falha na assinatura do aplicativo." }
Confirm-ReleaseSignature $exe
$signCommand = '-sLuminorSign=$q' + $signer + '$q sign /sha1 ' + $SigningThumbprint + ' /fd SHA256 /tr ' + $TimestampUrl + ' /td SHA256 $f'
& $InnoCompiler ("/DCertPath=" + $der) $signCommand (Join-Path $PSScriptRoot 'setup.iss')
if ($LASTEXITCODE -ne 0) { throw "Falha ao gerar o instalador assinado." }
$installer = Join-Path $dist 'Luminor-Suporte-Setup.exe'
Confirm-ReleaseSignature $installer
Get-FileHash -LiteralPath $installer -Algorithm SHA256

param(
    [string]$OutputDirectory,
    [string]$BuildDirectory,
    [ValidateSet('GUI', 'TUI')]
    [string]$Variant = 'GUI',
    [switch]$ReuseBuildDirectory
)

$ErrorActionPreference = 'Stop'

$root = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
function Resolve-BuildPath([string]$Path) {
    if ([System.IO.Path]::IsPathRooted($Path)) {
        return [System.IO.Path]::GetFullPath($Path)
    }
    return [System.IO.Path]::GetFullPath((Join-Path $root $Path))
}
$outputDir = if ([string]::IsNullOrWhiteSpace($OutputDirectory)) {
    Join-Path $root 'dist-single'
} else {
    Resolve-BuildPath $OutputDirectory
}
$buildRoot = if ([string]::IsNullOrWhiteSpace($BuildDirectory)) {
    Join-Path $root $(if ($Variant -eq 'TUI') { 'build\pyinstaller-tui' } else { 'build' })
} else {
    Resolve-BuildPath $BuildDirectory
}
$distDir = Join-Path $buildRoot 'pyinstaller-dist'
$workDir = Join-Path $buildRoot 'pyinstaller-work'
$sourceApp = Join-Path $distDir 'start_vm'
$outputName = if ($Variant -eq 'TUI') { 'HighNetTUI.exe' } else { 'HighNet.exe' }
$outputExe = Join-Path $outputDir $outputName
$specPath = if ($Variant -eq 'TUI') { Join-Path $root 'start_vm_tui.spec' } else { Join-Path $root 'start_vm.spec' }
$tuiRuntime = Join-Path $root 'tui\dist\highnet-tui-runtime.exe'
$csc = Join-Path $env:WINDIR 'Microsoft.NET\Framework64\v4.0.30319\csc.exe'
$signThumbprint = ($env:HIGHNET_SIGN_CERT_THUMBPRINT -replace '\s', '').ToUpperInvariant()
$requireSigned = $env:HIGHNET_REQUIRE_SIGNED_BUILD -eq '1'

if (-not ('HighNetAtomicFile' -as [type])) {
    Add-Type -TypeDefinition @'
using System.Runtime.InteropServices;
public static class HighNetAtomicFile
{
    [DllImport("kernel32.dll", EntryPoint = "MoveFileExW", CharSet = CharSet.Unicode, ExactSpelling = true, SetLastError = true)]
    public static extern bool MoveFileEx(string existingFileName, string newFileName, int flags);
}
'@
}

if ($requireSigned -and -not $signThumbprint) {
    throw 'HIGHNET_REQUIRE_SIGNED_BUILD=1 but HIGHNET_SIGN_CERT_THUMBPRINT is not set.'
}
if ($signThumbprint -and $signThumbprint -notmatch '^[0-9A-F]{40}$') {
    throw 'HIGHNET_SIGN_CERT_THUMBPRINT must be a SHA-1 certificate thumbprint.'
}

if ($Variant -eq 'GUI' -and (Get-Process -Name 'qemu-system-x86_64' -ErrorAction SilentlyContinue)) {
    throw 'Stop the VM before rebuilding the single-file client.'
}
if ($Variant -eq 'GUI' -and (Get-Process -Name 'start_vm' -ErrorAction SilentlyContinue)) {
    throw 'Close the HighNet desktop app before rebuilding.'
}
if ($Variant -eq 'TUI') {
    $activeTuiPackage = Get-CimInstance Win32_Process -Filter "Name = 'HighNetTUI.exe'" -ErrorAction SilentlyContinue |
        Where-Object { $_.ExecutablePath -and $_.ExecutablePath.Equals($outputExe, [System.StringComparison]::OrdinalIgnoreCase) }
    if ($activeTuiPackage) {
        throw 'Close the HighNet TUI built at the requested output path before replacing that executable.'
    }
}
if ($Variant -eq 'TUI') {
    $bun = if ($env:HIGHNET_BUN) { $env:HIGHNET_BUN } else { (Get-Command 'bun' -ErrorAction SilentlyContinue).Source }
    if (-not $bun -or -not (Test-Path -LiteralPath $bun)) {
        throw 'Bun 1.3.14 or newer is required to build the OpenTUI variant. Set HIGHNET_BUN or add bun to PATH.'
    }
    Push-Location (Join-Path $root 'tui')
    try {
        & $bun test
        if ($LASTEXITCODE -ne 0) { throw "OpenTUI tests failed with exit code $LASTEXITCODE." }
        & $bun run build
        if ($LASTEXITCODE -ne 0) { throw "OpenTUI build failed with exit code $LASTEXITCODE." }
    }
    finally {
        Pop-Location
    }
    if (-not (Test-Path -LiteralPath $tuiRuntime)) {
        throw "OpenTUI runtime executable was not produced: $tuiRuntime"
    }
}
if (-not (Test-Path $csc)) {
    throw 'The Windows .NET Framework C# compiler was not found.'
}
if (-not [string]::IsNullOrWhiteSpace($BuildDirectory) -and (Test-Path -LiteralPath $buildRoot) -and -not $ReuseBuildDirectory) {
    throw "The requested build directory already exists; refusing to overwrite it: $buildRoot"
}
if ($ReuseBuildDirectory -and -not (Test-Path -LiteralPath (Join-Path $sourceApp 'start_vm.exe'))) {
    throw "The requested build directory does not contain a reusable PyInstaller runtime: $buildRoot"
}
if (-not [string]::IsNullOrWhiteSpace($OutputDirectory) -and (Test-Path -LiteralPath $outputDir)) {
    throw "The requested output directory already exists; refusing to overwrite it: $outputDir"
}

New-Item -ItemType Directory -Path $buildRoot -Force | Out-Null
Push-Location $root
try {
    # PyInstaller reuses the cached EXE image and ignores changes to the
    # configured icon, so drop it to force the icon to be re-embedded.
    $cachedExe = Join-Path $workDir 'start_vm\start_vm.exe'
    if (Test-Path -LiteralPath $cachedExe) {
        Remove-Item -LiteralPath $cachedExe -Force
    }
    if (-not $ReuseBuildDirectory) {
        if ($Variant -eq 'TUI') { $env:HIGHNET_TUI_RUNTIME = $tuiRuntime } else { Remove-Item Env:HIGHNET_TUI_RUNTIME -ErrorAction SilentlyContinue }
        & pyinstaller --noconfirm --distpath $distDir --workpath $workDir $specPath
        if ($LASTEXITCODE -ne 0) {
            throw "PyInstaller failed with exit code $LASTEXITCODE."
        }
    }
}
finally {
    Remove-Item Env:HIGHNET_TUI_RUNTIME -ErrorAction SilentlyContinue
    Pop-Location
}

if (-not (Test-Path (Join-Path $sourceApp 'start_vm.exe'))) {
    throw "PyInstaller did not produce $sourceApp\start_vm.exe."
}
if ($Variant -eq 'GUI' -and -not (Test-Path (Join-Path $sourceApp '_internal\frontend\dist\index.html'))) {
    throw 'The desktop frontend is missing from the onedir runtime.'
}
if ($Variant -eq 'TUI' -and -not (Test-Path (Join-Path $sourceApp '_internal\tui\highnet-tui-runtime.exe'))) {
    throw 'The OpenTUI executable is missing from the onedir runtime.'
}
if ($Variant -eq 'TUI') {
    $autostartLauncher = Join-Path $sourceApp 'HighNetAutostart.exe'
    $autostartSource = Join-Path $PSScriptRoot 'HighNetAutostartLauncher.cs'
    & $csc /nologo /target:winexe "/out:$autostartLauncher" $autostartSource
    if ($LASTEXITCODE -ne 0 -or -not (Test-Path -LiteralPath $autostartLauncher)) {
        throw 'Could not compile the windowless TUI autostart launcher.'
    }
}

$workspace = Join-Path $buildRoot ('single-file-' + [guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Path $workspace -Force | Out-Null
New-Item -ItemType Directory -Path $outputDir -Force | Out-Null

try {
    Add-Type -AssemblyName System.IO.Compression
    $payloadZip = Join-Path $workspace 'runtime.zip'
    $zipStream = [System.IO.File]::Open(
        $payloadZip,
        [System.IO.FileMode]::CreateNew,
        [System.IO.FileAccess]::ReadWrite,
        [System.IO.FileShare]::None
    )
    $archive = [System.IO.Compression.ZipArchive]::new(
        $zipStream,
        [System.IO.Compression.ZipArchiveMode]::Create,
        $true
    )
    try {
        $rootPrefix = $sourceApp.TrimEnd('\') + '\'
        $files = Get-ChildItem -LiteralPath $sourceApp -File -Recurse -Force
        foreach ($file in $files) {
            # VM state is persistent data, not part of the executable payload.
            if ($file.Name -ieq 'compute.qcow2' -or $file.Name -ieq '.highnet-build-id') {
                continue
            }
            $relative = $file.FullName.Substring($rootPrefix.Length).Replace('\', '/')
            $entry = $archive.CreateEntry(
                $relative,
                [System.IO.Compression.CompressionLevel]::Optimal
            )
            try {
                $input = [System.IO.File]::OpenRead($file.FullName)
            }
            catch [System.IO.FileNotFoundException] {
                # PyInstaller can enumerate zero-byte QEMU cache placeholders
                # that disappear before COLLECT finishes on Windows. Preserve
                # the empty asset in the archive; fail for every non-empty file.
                if ($file.Length -ne 0) { throw }
                $entryStream = $entry.Open()
                $entryStream.Dispose()
                continue
            }
            try {
                $entryStream = $entry.Open()
                try { $input.CopyTo($entryStream) }
                finally { $entryStream.Dispose() }
            }
            finally {
                $input.Dispose()
            }
        }
    }
    finally {
        $archive.Dispose()
        $zipStream.Dispose()
    }

    $bootstrapSource = Join-Path $workspace 'HighNetBootstrapper.generated.cs'
    $bootstrapTemplate = [System.IO.File]::ReadAllText(
        (Join-Path $PSScriptRoot 'HighNetBootstrapper.cs')
    )
    $bootstrapCode = $bootstrapTemplate.Replace(
        '@@EXPECTED_SIGNER_THUMBPRINT@@',
        $signThumbprint
    ).Replace(
        '@@RUNTIME_DIRECTORY_NAME@@',
        $(if ($Variant -eq 'TUI') { 'runtime-tui' } else { 'runtime' })
    ).Replace(
        '@@DEFAULT_LAUNCH_ARGUMENT@@',
        $(if ($Variant -eq 'TUI') { '--highnet-tui' } else { '' })
    ).Replace(
        '@@MUTEX_NAME@@',
        $(if ($Variant -eq 'TUI') { 'Local\\HighNetTuiSingleFileLauncher' } else { 'Local\\HighNetSingleFileLauncher' })
    )
    [System.IO.File]::WriteAllText(
        $bootstrapSource,
        $bootstrapCode,
        [System.Text.UTF8Encoding]::new($false)
    )
    $bootstrap = Join-Path $workspace 'HighNetBootstrapper.exe'
    $assets = Join-Path $PSScriptRoot 'assets'
    $bootstrapManifest = if ($Variant -eq 'TUI') {
        Join-Path $PSScriptRoot 'HighNetTuiBootstrapper.manifest'
    } else {
        Join-Path $PSScriptRoot 'HighNetBootstrapper.manifest'
    }
    foreach ($asset in @('highnet.ico', 'splash-bg.jpg', 'splash-icon.png')) {
        if (-not (Test-Path -LiteralPath (Join-Path $assets $asset))) {
            throw "Bootstrapper asset is missing: $asset"
        }
    }
    $bootstrapTarget = if ($Variant -eq 'TUI') { '/target:exe' } else { '/target:winexe' }
    & $csc /nologo $bootstrapTarget "/out:$bootstrap" `
        "/win32manifest:$bootstrapManifest" `
        "/win32icon:$(Join-Path $assets 'highnet.ico')" `
        "/resource:$(Join-Path $assets 'splash-bg.jpg'),HighNetSplashBg" `
        "/resource:$(Join-Path $assets 'splash-icon.png'),HighNetSplashIcon" `
        /reference:System.IO.Compression.dll `
        /reference:System.Drawing.dll `
        /reference:System.Windows.Forms.dll `
        $bootstrapSource
    if ($LASTEXITCODE -ne 0) {
        throw "Bootstrapper compilation failed with exit code $LASTEXITCODE."
    }

    $candidateExe = Join-Path $workspace 'HighNet.candidate.exe'
    $payloadLength = (Get-Item -LiteralPath $payloadZip).Length
    $payloadHash = (Get-FileHash -LiteralPath $payloadZip -Algorithm SHA256).Hash
    $payloadHashBytes = New-Object byte[] 32
    for ($i = 0; $i -lt $payloadHashBytes.Length; $i++) {
        $payloadHashBytes[$i] = [Convert]::ToByte($payloadHash.Substring($i * 2, 2), 16)
    }
    $buildId = (Get-Date).ToUniversalTime().ToString('yyyyMMddHHmmss')
    $idBytes = [System.Text.Encoding]::ASCII.GetBytes($buildId.PadRight(32, [char]0))
    $magic = [System.Text.Encoding]::ASCII.GetBytes('HNETPKG1')
    $output = [System.IO.File]::Open(
        $candidateExe,
        [System.IO.FileMode]::CreateNew,
        [System.IO.FileAccess]::Write,
        [System.IO.FileShare]::None
    )
    try {
        $stub = [System.IO.File]::OpenRead($bootstrap)
        try { $stub.CopyTo($output) } finally { $stub.Dispose() }
        $payload = [System.IO.File]::OpenRead($payloadZip)
        try { $payload.CopyTo($output) } finally { $payload.Dispose() }
        $lengthBytes = [System.BitConverter]::GetBytes([long]$payloadLength)
        $output.Write($lengthBytes, 0, $lengthBytes.Length)
        $output.Write($idBytes, 0, $idBytes.Length)
        $output.Write($payloadHashBytes, 0, $payloadHashBytes.Length)
        $output.Write($magic, 0, $magic.Length)
    }
    finally {
        $output.Dispose()
    }

    if ($signThumbprint) {
        $certificate = Get-ChildItem Cert:\CurrentUser\My,Cert:\LocalMachine\My `
            -ErrorAction SilentlyContinue |
            Where-Object { $_.Thumbprint -eq $signThumbprint -and $_.HasPrivateKey } |
            Select-Object -First 1
        if (-not $certificate) {
            throw 'The requested Authenticode certificate with a private key was not found.'
        }
        $signTool = Get-Command 'signtool.exe' -ErrorAction SilentlyContinue
        if (-not $signTool) {
            throw 'signtool.exe is required when HIGHNET_SIGN_CERT_THUMBPRINT is set.'
        }
        $timestampUrl = $env:HIGHNET_TIMESTAMP_URL
        if (-not $timestampUrl) {
            $timestampUrl = 'https://timestamp.digicert.com'
        }
        & $signTool.Source sign /sha1 $signThumbprint /fd SHA256 /tr $timestampUrl /td SHA256 $candidateExe
        if ($LASTEXITCODE -ne 0) {
            throw "Authenticode signing failed with exit code $LASTEXITCODE."
        }
        & $signTool.Source verify /pa /v $candidateExe
        if ($LASTEXITCODE -ne 0) {
            throw "Authenticode verification failed with exit code $LASTEXITCODE."
        }
        $signature = Get-AuthenticodeSignature -FilePath $candidateExe
        if ($signature.Status -ne 'Valid' -or
            $signature.SignerCertificate.Thumbprint -ne $signThumbprint) {
            throw 'The packaged EXE is not signed by the configured trusted publisher.'
        }
    }
    elseif ($requireSigned) {
        throw 'A signed release is required but no signing certificate was selected.'
    }

    if (Test-Path -LiteralPath $outputExe) {
        # A same-volume rename replaces the old image atomically without making
        # another multi-gigabyte copy. On failure the original EXE stays intact.
        if (-not [HighNetAtomicFile]::MoveFileEx($candidateExe, $outputExe, 0x1 -bor 0x8)) {
            $errorCode = [Runtime.InteropServices.Marshal]::GetLastWin32Error()
            throw "Atomic EXE replacement failed with Win32 error $errorCode; the existing EXE was left in place."
        }
    }
    else {
        [System.IO.File]::Move($candidateExe, $outputExe)
    }

    Write-Output "Single-file client built: $outputExe"
    Write-Output ("Payload size: {0:N2} GB" -f ((Get-Item $outputExe).Length / 1GB))
    if (-not $signThumbprint) {
        Write-Warning 'Unsigned development build. Production releases must set HIGHNET_REQUIRE_SIGNED_BUILD=1 and HIGHNET_SIGN_CERT_THUMBPRINT.'
    }
}
finally {
    Remove-Item -LiteralPath $workspace -Recurse -Force -ErrorAction SilentlyContinue
}

$ErrorActionPreference = 'Stop'

$root = Join-Path $env:LOCALAPPDATA (
    'Temp\opencode\highnet-bootstrapper-test-' + [guid]::NewGuid().ToString('N')
)
New-Item -ItemType Directory -Path $root -Force | Out-Null

try {
    $bootstrapSource = Join-Path $PSScriptRoot 'HighNetBootstrapper.cs'
    $source = [System.IO.File]::ReadAllText($bootstrapSource).Replace(
        '@@EXPECTED_SIGNER_THUMBPRINT@@',
        ''
    ).Replace('@@RUNTIME_DIRECTORY_NAME@@', 'runtime').Replace(
        '@@DEFAULT_LAUNCH_ARGUMENT@@',
        ''
    ).Replace('@@MUTEX_NAME@@', 'Local\\HighNetBootstrapperSmoke')
    $sourcePath = Join-Path $root 'HighNetBootstrapper.cs'
    [System.IO.File]::WriteAllText(
        $sourcePath,
        $source,
        [System.Text.UTF8Encoding]::new($false)
    )

    $manifestPath = Join-Path $root 'asInvoker.manifest'
    @'
<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<assembly xmlns="urn:schemas-microsoft-com:asm.v1" manifestVersion="1.0">
  <assemblyIdentity version="1.0.0.0" processorArchitecture="*" name="HighNet.BootstrapperSmoke" type="win32"/>
  <trustInfo xmlns="urn:schemas-microsoft-com:asm.v3">
    <security>
      <requestedPrivileges>
        <requestedExecutionLevel level="asInvoker" uiAccess="false"/>
      </requestedPrivileges>
    </security>
  </trustInfo>
</assembly>
'@ | Set-Content -LiteralPath $manifestPath -Encoding utf8

    $compiler = Join-Path $env:WINDIR 'Microsoft.NET\Framework64\v4.0.30319\csc.exe'
    if (-not (Test-Path -LiteralPath $compiler)) {
        throw 'The Windows .NET Framework C# compiler was not found.'
    }
    $stubPath = Join-Path $root 'HighNetBootstrapper.exe'
    & $compiler /nologo /target:winexe "/out:$stubPath" `
        "/win32manifest:$manifestPath" `
        /reference:System.IO.Compression.dll `
        /reference:System.Windows.Forms.dll `
        $sourcePath
    if ($LASTEXITCODE -ne 0) {
        throw "Bootstrapper test compilation failed with exit code $LASTEXITCODE."
    }

    Add-Type -AssemblyName System.IO.Compression
    $payloadPath = Join-Path $root 'runtime.zip'
    $zipStream = [System.IO.File]::Open(
        $payloadPath,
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
        $entry = $archive.CreateEntry('runtime/test.txt')
        $entryStream = $entry.Open()
        try {
            $fixture = [System.Text.Encoding]::ASCII.GetBytes('payload integrity fixture')
            $entryStream.Write($fixture, 0, $fixture.Length)
        }
        finally {
            $entryStream.Dispose()
        }
    }
    finally {
        $archive.Dispose()
        $zipStream.Dispose()
    }

    $payload = [System.IO.File]::ReadAllBytes($payloadPath)
    $hashAlgorithm = [System.Security.Cryptography.SHA256]::Create()
    try { $payloadHash = $hashAlgorithm.ComputeHash($payload) }
    finally { $hashAlgorithm.Dispose() }

    $packagePath = Join-Path $root 'HighNet.fixture.exe'
    $package = [System.IO.File]::Open(
        $packagePath,
        [System.IO.FileMode]::CreateNew,
        [System.IO.FileAccess]::Write,
        [System.IO.FileShare]::None
    )
    try {
        $stub = [System.IO.File]::ReadAllBytes($stubPath)
        $package.Write($stub, 0, $stub.Length)
        $package.Write($payload, 0, $payload.Length)

        $footer = [System.IO.MemoryStream]::new()
        try {
            $length = [System.BitConverter]::GetBytes([long]$payload.Length)
            $footer.Write($length, 0, $length.Length)
            $buildId = [System.Text.Encoding]::ASCII.GetBytes(
                ('integrity-smoke'.PadRight(32, [char]0))
            )
            $footer.Write($buildId, 0, $buildId.Length)
            $footer.Write($payloadHash, 0, $payloadHash.Length)
            $magic = [System.Text.Encoding]::ASCII.GetBytes('HNETPKG1')
            $footer.Write($magic, 0, $magic.Length)
            $footerBytes = $footer.ToArray()
            $package.Write($footerBytes, 0, $footerBytes.Length)
        }
        finally {
            $footer.Dispose()
        }
    }
    finally {
        $package.Dispose()
    }

    $valid = Start-Process -FilePath $packagePath `
        -ArgumentList '--verify-package' -Wait -PassThru -WindowStyle Hidden
    if ($valid.ExitCode -ne 0) {
        throw "Bootstrapper rejected the valid payload (exit $($valid.ExitCode))."
    }

    $tampered = [System.IO.File]::Open(
        $packagePath,
        [System.IO.FileMode]::Open,
        [System.IO.FileAccess]::ReadWrite,
        [System.IO.FileShare]::None
    )
    try {
        $payloadOffset = $tampered.Length - 80 - $payload.Length
        $tampered.Position = $payloadOffset + 10
        $original = $tampered.ReadByte()
        $tampered.Position = $payloadOffset + 10
        $tampered.WriteByte([byte]($original -bxor 1))
    }
    finally {
        $tampered.Dispose()
    }

    $invalid = Start-Process -FilePath $packagePath `
        -ArgumentList '--verify-package' -Wait -PassThru -WindowStyle Hidden
    if ($invalid.ExitCode -eq 0) {
        throw 'Bootstrapper accepted a payload modified after packaging.'
    }

    $pinnedSource = [System.IO.File]::ReadAllText($bootstrapSource).Replace(
        '@@EXPECTED_SIGNER_THUMBPRINT@@',
        '0000000000000000000000000000000000000000'
    ).Replace('@@RUNTIME_DIRECTORY_NAME@@', 'runtime').Replace(
        '@@DEFAULT_LAUNCH_ARGUMENT@@',
        ''
    ).Replace('@@MUTEX_NAME@@', 'Local\\HighNetBootstrapperPinnedSmoke')
    $pinnedSourcePath = Join-Path $root 'HighNetBootstrapper.pinned.cs'
    [System.IO.File]::WriteAllText(
        $pinnedSourcePath,
        $pinnedSource,
        [System.Text.UTF8Encoding]::new($false)
    )
    $pinnedStubPath = Join-Path $root 'HighNetBootstrapper.pinned.exe'
    & $compiler /nologo /target:winexe "/out:$pinnedStubPath" `
        "/win32manifest:$manifestPath" `
        /reference:System.IO.Compression.dll `
        /reference:System.Windows.Forms.dll `
        $pinnedSourcePath
    if ($LASTEXITCODE -ne 0) {
        throw "Pinned bootstrapper compilation failed with exit code $LASTEXITCODE."
    }

    $pinnedPackagePath = Join-Path $root 'HighNet.pinned.fixture.exe'
    $pinnedPackage = [System.IO.File]::Open(
        $pinnedPackagePath,
        [System.IO.FileMode]::CreateNew,
        [System.IO.FileAccess]::Write,
        [System.IO.FileShare]::None
    )
    try {
        $pinnedStub = [System.IO.File]::ReadAllBytes($pinnedStubPath)
        $pinnedPackage.Write($pinnedStub, 0, $pinnedStub.Length)
        $pinnedPackage.Write($payload, 0, $payload.Length)
        $pinnedPackage.Write($footerBytes, 0, $footerBytes.Length)
    }
    finally {
        $pinnedPackage.Dispose()
    }

    $unsignedPinned = Start-Process -FilePath $pinnedPackagePath `
        -ArgumentList '--verify-package' -Wait -PassThru -WindowStyle Hidden
    if ($unsignedPinned.ExitCode -eq 0) {
        throw 'Production-pinned bootstrapper accepted an unsigned executable.'
    }

    Write-Output 'Bootstrapper integrity smoke passed: valid payload accepted; modified payload and unsigned pinned package rejected.'
}
finally {
    Remove-Item -LiteralPath $root -Recurse -Force -ErrorAction SilentlyContinue
}

# The openDMT3 server @VERSION@ on Windows with one command, for this Windows user, without Docker or Python and with
# no administrator's rights:
#
#   irm https://github.com/kanggu12/openDMT3/releases/download/v@VERSION@/opendmt3-server-@VERSION@-windows-installer.ps1 | iex
#
# It takes this release's Windows server package (opendmt3-server-@VERSION@-windows-x64.zip), checked against the
# release's SHA-256 sums (opendmt3-@VERSION@-sha256sums.txt), into %LOCALAPPDATA%\Programs\opendmt3-server
# (OPENDMT3_SERVER_DIR says where), and puts that folder on this user's PATH, so opendmt3-server runs by name in a new
# terminal, and in this window too. The package brings its own Python, the official 7-Zip and the launcher's installer
# for the Download page; the data (accounts, plays, backups, settings) is in its data folder, beside the program, which
# every version keeps. A first install (no program there before) ends with the server started in the background, as
# the package's own first start does: with no account yet, the browser opens the admin pages' first-run page, where the
# owner's account is made, and the server's banner names the site's and the admin pages' addresses.
# Run again, or a newer release's, it unpacks this version's package first and starts it once (--version), while the
# running server goes on; only then it stops the server it finds running, puts the new program in place, the data
# folder moved into it, and starts it again. A step that fails before the stop (a download, a checksum, a package that
# does not start on this PC) leaves the running server as it was, and says so.
#
#   $env:OPENDMT3_SERVER_UNINSTALL = '1'; irm <the same address> | iex
#       (the server stopped and its firewall rules taken out, the program and its PATH entry removed, the data kept)
#
# Everything runs in a script block of its own: run through iex, the script shares the caller's session, and a
# failure must end the install, not the person's PowerShell window, nor leave settings like ErrorActionPreference
# behind. Windows PowerShell 5.1 runs it, as every Windows 10 and 11 has it.
& {
  $ErrorActionPreference = 'Stop'
  # Windows PowerShell 5.1 speaks only older TLS unless told otherwise.
  [Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12

  # The release this script installs: packaging/release_files.py writes it into the copy each release carries.
  $version = '@VERSION@'
  $repo = 'kanggu12/openDMT3'
  # Where the release's files come from; OPENDMT3_SERVER_FILES names a folder of them instead (the install's tests).
  $files = if ($env:OPENDMT3_SERVER_FILES) { $env:OPENDMT3_SERVER_FILES } else { "https://github.com/$repo/releases/download/v$version" }
  $dir = if ($env:OPENDMT3_SERVER_DIR) { $env:OPENDMT3_SERVER_DIR } else { Join-Path $env:LOCALAPPDATA 'Programs\opendmt3-server' }
  $dir = $dir.TrimEnd('\')
  $exe = Join-Path $dir 'opendmt3-server.exe'

  function Say([string] $text) { Write-Host $text }
  function Fail([string] $text) { throw "opendmt3-server install: $text" }

  # The words in the language Windows is shown in: Korean, else English (as the server's and the launcher's own). The
  # Korean travels in this script as base64, the script itself ASCII alone: Windows PowerShell 5.1 reads what irm
  # downloads as Latin-1, and any other letter would come out garbled.
  # Each line's words by its key: the English (a format, its {0}, {1} the values in order) and the Korean as the
  # base64 of its UTF-8, in pieces (tests/test_release_files.py holds each Korean as it reads).
  $words = @{
    added = @('added {0} to your PATH: opendmt3-server runs by name, in this window and in new ones',
      ('ezB9IO2PtOuNlOulvCBQQVRI7JeQIOuEo+yXiOyKteuLiOuLpC4g7J20IOywveqzvCDsg4gg7LC97JeQ7IScIG9wZW5kbXQz' +
      'LXNlcnZlcuulvCDsnbTrpoTrp4zsnLzroZwg7Iuk7ZaJ7ZWp64uI64uk'))
    removed = @('The openDMT3 server is removed. Its data stays in {0} (delete that folder to remove it too).',
      ('b3BlbkRNVDMg7ISc67KE66W8IOyngOyboOyKteuLiOuLpC4g642w7J207YSw64qUIHswfSDtj7TrjZTsl5Ag64Ko7JWEIOye' +
      'iOyKteuLiOuLpCjqt7gg7Y+0642U66W8IOyngOyasOuptCDrjbDsnbTthLDrj4Qg7KeA7JuM7KeR64uI64ukKS4='))
    not_release_copy = @('run the copy a release carries (its version is written in)',
      ('66a066as7Iqk7JeQIOuToCDsgqzrs7jsnYQg7Iuk7ZaJ7ZWY7IS47JqUKOuyhOyghOydtCDsoIHtmIAg7J6I7Iq164uI64uk' +
      'KQ=='))
    no_package = @('no package for {0}',
      'ezB97JqpIO2MqO2CpOyngOqwgCDsl4bsirXri4jri6Q=')
    into = @('openDMT3 server {0} for Windows into {1}',
      'b3BlbkRNVDMg7ISc67KEIHswfShXaW5kb3dzKSDshKTsuZgg7JyE7LmYOiB7MX0=')
    no_download = @('could not download {0}',
      '64K066Ck67Cb7KeAIOuqu+2WiOyKteuLiOuLpDogezB9')
    no_file = @('no {0} in {1}',
      '7JeG64qUIO2MjOydvDogezB9ICh7MX0g7JWIKQ==')
    no_sum = @('the release''s SHA-256 sums name no {0}',
      '66a066as7Iqk7J2YIFNIQS0yNTYg66qp66Gd7JeQIOyXhuuKlCDtjIzsnbw6IHswfQ==')
    not_release = @('{0} is not the release''s (its SHA-256 differs): run this again',
      ('66a066as7Iqk7J2YIO2MjOydvOydtCDslYTri5nri4jri6QoU0hBLTI1NuydtCDri6TrpoXri4jri6QpOiB7MH0uIOuLpOyL' +
      'nCDsi6TtlontlZjshLjsmpQ='))
    unchanged_running = @('nothing was changed: the server runs as it was',
      '67CU64CQIOqyg+ydgCDsl4bsirXri4jri6QuIOyEnOuyhOuKlCDqt7jrjIDroZwg7Iuk7ZaJIOykkeyeheuLiOuLpA==')
    unchanged = @('nothing was changed',
      '67CU64CQIOqyg+ydgCDsl4bsirXri4jri6Q=')
    not_unpacked = @('{0} could not be unpacked ({1}); {2}',
      '7ZKAIOyImCDsl4bsirXri4jri6Q6IHswfSAoezF9KS4gezJ9')
    no_program = @('{0} holds no {1}; {2}',
      'ezB9IOyViOyXkCB7MX0g7YyM7J287J20IOyXhuyKteuLiOuLpC4gezJ9')
    not_starting = @('the package does not start on this PC ({0}); {1}',
      '7Yyo7YKk7KeA6rCAIOydtCBQQ+yXkOyEnCDsi5zsnpHrkJjsp4Ag7JWK7Iq164uI64ukKHswfSkuIHsxfQ==')
    not_in_place = @('the new version could not be put in place in {0} ({1}); the old one is back',
      ('7IOIIOuyhOyghOydhCB7MH3sl5Ag64Sj7KeAIOuqu+2VtCDsnbTsoIQg67KE7KCE7Jy866GcIOuQmOuPjOuguOyKteuLiOuL' +
      'pCh7MX0p'))
    not_started = @('The server is installed, not started: opendmt3-server start starts it once that is fixed.',
      ('7ISc67KE66W8IOyEpOy5mO2WiOyngOunjCDsi5zsnpHtlZjsp4Ag66q77ZaI7Iq164uI64ukLiDsm5DsnbjsnYQg6rOg7Lmc' +
      'IOuSpCBvcGVuZG10My1zZXJ2ZXIgc3RhcnTroZwg7Iuc7J6R7ZWY7IS47JqULg=='))
    next = @('Next:',
      '64uk7J2MIO2VoCDsnbw6')
    next_start = @('  opendmt3-server start                the server, in the background',
      ('ICBvcGVuZG10My1zZXJ2ZXIgc3RhcnQgICAgICAgICAgICAgICAg7ISc67KE66W8IOuwseq3uOudvOyatOuTnOyXkOyEnCDs' +
      'i5zsnpE='))
    next_admin = @(('  opendmt3-server setup --admin BOSS   the owner''s account here instead (its password' +
      ' printed)'),
      ('ICBvcGVuZG10My1zZXJ2ZXIgc2V0dXAgLS1hZG1pbiBCT1NTICAg7Jq07JiB7J6QIOqzhOygleydhCDsl6zquLDshJwg66eM' +
      '65Ok6riwKOu5hOuwgOuyiO2YuOuKlCDtmZTrqbTsl5Ag64KY7Ji164uI64ukKQ=='))
    next_catalog = @(('  opendmt3-server catalog PATH         the song list from your client data (a folder or' +
      ' an archive)'),
      ('ICBvcGVuZG10My1zZXJ2ZXIgY2F0YWxvZyBQQVRIICAgICAgICAg7YG065287J207Ja47Yq4IOuNsOydtO2EsCjtj7TrjZTr' +
      'gpgg7JWV7LaVIO2MjOydvCnsl5DshJwg6rOhIOuqqeuhnSDsnb3quLA='))
    next_firewall = @(('  opendmt3-server firewall             its ports opened (Windows asks for an' +
      ' administrator''s yes)'),
      ('ICBvcGVuZG10My1zZXJ2ZXIgZmlyZXdhbGwgICAgICAgICAgICAg7Y+s7Yq4IOyXtOq4sChXaW5kb3dz6rCAIOq0gOumrOye' +
      'kCDtl4jrnb3snYQg66y77Iq164uI64ukKQ=='))
    next_help = @('  opendmt3-server --help               every command',
      'ICBvcGVuZG10My1zZXJ2ZXIgLS1oZWxwICAgICAgICAgICAgICAg66qo65OgIOuqheuguQ==')
    program = @('The program: {0}',
      '7ZSE66Gc6re4656oOiB7MH0=')
    players = @('Players',
      '7ZSM66CI7J207Ja0IOyCrOydtO2KuA==')
    admin_pages = @('The admin pages',
      '6rSA66asIO2OmOydtOyngA==')
  }
  $korean = [Globalization.CultureInfo]::CurrentUICulture.TwoLetterISOLanguageName -eq 'ko'
  # A line's Korean, whatever language this install speaks in (the status lines' names, said in either).
  function Ko([string] $key) { return [Text.Encoding]::UTF8.GetString([Convert]::FromBase64String($words[$key][1])) }
  # A line in this install's language (a format: -f puts its values in).
  function T([string] $key) { if ($korean) { return Ko $key } return $words[$key][0] }

  # The package's programs write UTF-8 into a pipe, which Windows PowerShell reads in the console's own code page
  # unless told: told for the time one runs (its Korean lines come out whole), then put back.
  function Start-Utf8 {
    try {
      $was = [Console]::OutputEncoding
      [Console]::OutputEncoding = New-Object Text.UTF8Encoding $false
      return $was
    } catch { return $null }
  }
  function Stop-Utf8($was) { if ($null -ne $was) { try { [Console]::OutputEncoding = $was } catch { } } }

  # A program of the package, run with its output on the console (or nowhere, -Quiet), its exit code returned: the
  # output goes to the host, not into what the function returns. Its error output is not turned into PowerShell's
  # errors (Windows PowerShell does that to a native program's standard error under Stop).
  function Run([string] $program, [string[]] $arguments, [switch] $Quiet) {
    $before = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    $was = Start-Utf8
    try {
      if ($Quiet) { & $program @arguments *> $null } else { & $program @arguments 2>&1 | Out-Host }
      return $LASTEXITCODE
    } finally {
      $ErrorActionPreference = $before
      Stop-Utf8 $was
    }
  }

  # A program of the package, its output lines returned (its error output dropped, not turned into PowerShell's errors).
  function Lines([string] $program, [string[]] $arguments) {
    $before = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    $was = Start-Utf8
    try { return @(& $program @arguments 2>$null) } finally { $ErrorActionPreference = $before; Stop-Utf8 $was }
  }

  # Whether the installed server runs: its status says 0 (it answers) or 1 (it runs and does not answer yet); 3 is
  # none running, as is no program.
  function Running {
    if (-not (Test-Path -LiteralPath $exe -PathType Leaf)) { return $false }
    $code = Run $exe @('status') -Quiet
    return ($code -eq 0 -or $code -eq 1)
  }

  # This user's PATH, read and written as it is stored, so entries like %USERPROFILE%\bin keep their variables. A
  # PATH stored as a plain string stays one; any other, or a new one, is one Windows expands. $add puts the folder in
  # once; without it the folder is taken out. Windows is told the environment changed, so new terminals see it:
  # setting a variable through .NET sends that message.
  function Set-UserPath([bool] $add) {
    $key = [Microsoft.Win32.Registry]::CurrentUser.OpenSubKey('Environment', $true)
    try {
      $stored = [string]$key.GetValue('Path', '', [Microsoft.Win32.RegistryValueOptions]::DoNotExpandEnvironmentNames)
      $kind = [Microsoft.Win32.RegistryValueKind]::ExpandString
      if ($null -ne $key.GetValue('Path') -and $key.GetValueKind('Path') -eq [Microsoft.Win32.RegistryValueKind]::String) {
        $kind = [Microsoft.Win32.RegistryValueKind]::String
      }
      $entries = @($stored -split ';' | Where-Object { $_ })
      $ours = @($entries | Where-Object { [Environment]::ExpandEnvironmentVariables($_).TrimEnd('\') -eq $dir })
      # This window too: iex runs this script in the caller's own process, whose PATH the next commands typed there
      # read, so opendmt3-server runs by name at once (a new terminal reads the user's PATH above).
      $here = @($env:Path -split ';' | Where-Object { $_ -and $_.TrimEnd('\') -ne $dir })
      if ($add) { $here += $dir }
      $env:Path = $here -join ';'
      if ($add -and $ours.Count -eq 0) {
        $key.SetValue('Path', (@($entries + $dir) -join ';'), $kind)
        Say ((T added) -f $dir)
      } elseif (-not $add -and $ours.Count -gt 0) {
        $key.SetValue('Path', (@($entries | Where-Object { $ours -notcontains $_ }) -join ';'), $kind)
      } else {
        return
      }
      [Environment]::SetEnvironmentVariable('OPENDMT3_SERVER_INSTALLING', '1', 'User')
      [Environment]::SetEnvironmentVariable('OPENDMT3_SERVER_INSTALLING', $null, 'User')
    } finally {
      $key.Close()
    }
  }

  if ($env:OPENDMT3_SERVER_UNINSTALL -eq '1') {
    if (Test-Path -LiteralPath $exe -PathType Leaf) {
      # The server stops by its own command, which also takes out the firewall rules it made (Windows asks for an
      # administrator only when there is one to take out); the data stays.
      $null = Run $exe @('remove')
    }
    # Everything of the program goes; the data folder stays where it is.
    if (Test-Path -LiteralPath $dir) {
      Get-ChildItem -LiteralPath $dir -Force | Where-Object { $_.Name -ne 'data' } | Remove-Item -Recurse -Force
    }
    Set-UserPath $false
    Say ((T removed) -f "$dir\data")
    return
  }

  if ($version -notmatch '^\d+\.\d+\.\d+') { Fail (T not_release_copy) }
  # The package is for x64; Windows 11 on Arm runs it as it runs every x64 program.
  $machine = if ($env:PROCESSOR_ARCHITEW6432) { $env:PROCESSOR_ARCHITEW6432 } else { $env:PROCESSOR_ARCHITECTURE }
  if ($machine -ne 'AMD64' -and $machine -ne 'ARM64') { Fail ((T no_package) -f $machine) }

  # Every file of a release starts with the name, the part and the version, and the zip holds a folder of the same
  # name: opendmt3-server-@VERSION@-windows-x64.
  $name = "opendmt3-server-$version-windows-x64"
  $archive = "$name.zip"
  $sums = "opendmt3-$version-sha256sums.txt"
  $work = Join-Path ([IO.Path]::GetTempPath()) ('opendmt3-server-' + [Guid]::NewGuid().ToString('N'))
  New-Item -ItemType Directory -Path $work | Out-Null
  try {
    Say ((T into) -f $version, $dir)
    # The release's two files: from the folder of them, or downloaded.
    foreach ($file in @($archive, $sums)) {
      if ($files -match '^https?://') {
        try { (New-Object Net.WebClient).DownloadFile("$files/$file", (Join-Path $work $file)) }
        catch { Fail ((T no_download) -f "$files/$file") }
      } else {
        try { Copy-Item -LiteralPath (Join-Path $files $file) -Destination (Join-Path $work $file) }
        catch { Fail ((T no_file) -f $file, $files) }
      }
    }
    # The package as the release made it, or nothing at all. Get-FileHash is missing from some PowerShell setups, so
    # the hash is computed directly.
    $line = Get-Content -LiteralPath (Join-Path $work $sums) | Where-Object { $_ -match ('  ' + [regex]::Escape($archive) + '$') } | Select-Object -First 1
    if (-not $line) { Fail ((T no_sum) -f $archive) }
    $want = ($line -split ' ')[0]
    $sha = [Security.Cryptography.SHA256]::Create()
    $stream = [IO.File]::OpenRead((Join-Path $work $archive))
    try { $got = -join ($sha.ComputeHash($stream) | ForEach-Object { $_.ToString('x2') }) } finally { $stream.Close() }
    if ($got -ne $want) { Fail ((T not_release) -f $archive) }

    # A first install: no program here yet (the data alone may be, kept by a removal), so the end starts the server.
    # An install again, or an update, leaves a stopped server stopped.
    $firstInstall = -not (Test-Path -LiteralPath $exe -PathType Leaf)
    $wasRunning = Running
    $unchanged = if ($wasRunning) { T unchanged_running } else { T unchanged }
    # This version's package unpacked beside the installed one (on the same disk, so putting it in place is a rename),
    # then started once: a package this PC cannot run stops here.
    $parent = Split-Path -Parent $dir
    New-Item -ItemType Directory -Path $parent -Force | Out-Null
    $incoming = "$dir.incoming"
    if (Test-Path -LiteralPath $incoming) { Remove-Item -LiteralPath $incoming -Recurse -Force }
    # .NET's own zip reader: Windows PowerShell's Expand-Archive takes minutes over the package's thousands of files.
    try {
      Add-Type -AssemblyName System.IO.Compression.FileSystem
      [IO.Compression.ZipFile]::ExtractToDirectory((Join-Path $work $archive), $incoming)
    } catch {
      if (Test-Path -LiteralPath $incoming) { Remove-Item -LiteralPath $incoming -Recurse -Force }
      Fail ((T not_unpacked) -f $archive, $_.Exception.Message, $unchanged)
    }
    $new = Join-Path $incoming $name
    $newExe = Join-Path $new 'opendmt3-server.exe'
    if (-not (Test-Path -LiteralPath $newExe -PathType Leaf)) {
      Remove-Item -LiteralPath $incoming -Recurse -Force
      Fail ((T no_program) -f $archive, "$name\opendmt3-server.exe", $unchanged)
    }
    # It must answer with its own version: anything else (Windows' word for a program it cannot run, nothing at all)
    # is a package this PC does not run.
    $before = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    try { $said = (& $newExe --version 2>&1 | Out-String).Trim() } catch { $said = $_.Exception.Message } finally { $ErrorActionPreference = $before }
    if ($said -ne "openDMT3 server $version") {
      Remove-Item -LiteralPath $incoming -Recurse -Force
      Fail ((T not_starting) -f $said, $unchanged)
    }

    # Now the running server stops, by its own command, and starts again at the end on the new version.
    if ($wasRunning) { $null = Run $exe @('stop') }
    # The installed program is set aside whole, the new one put in its place and the data folder moved into it: put
    # back if that fails, and the old server started again.
    $aside = "$dir.replaced"
    if (Test-Path -LiteralPath $aside) { Remove-Item -LiteralPath $aside -Recurse -Force }
    $had = Test-Path -LiteralPath $dir
    try {
      if ($had) { Move-Item -LiteralPath $dir -Destination $aside }
      Move-Item -LiteralPath $new -Destination $dir
      if ($had -and (Test-Path -LiteralPath (Join-Path $aside 'data'))) {
        Move-Item -LiteralPath (Join-Path $aside 'data') -Destination (Join-Path $dir 'data')
      }
    } catch {
      $why = $_.Exception.Message
      if ($had -and (Test-Path -LiteralPath $aside)) {
        if (Test-Path -LiteralPath (Join-Path $dir 'data')) { Move-Item -LiteralPath (Join-Path $dir 'data') -Destination (Join-Path $aside 'data') }
        if (Test-Path -LiteralPath $dir) { Remove-Item -LiteralPath $dir -Recurse -Force }
        Move-Item -LiteralPath $aside -Destination $dir
        if ($wasRunning) { $null = Run $exe @('start') }
      }
      Fail ((T not_in_place) -f $dir, $why)
    }
    if (Test-Path -LiteralPath $aside) { Remove-Item -LiteralPath $aside -Recurse -Force }
    if (Test-Path -LiteralPath $incoming) { Remove-Item -LiteralPath $incoming -Recurse -Force }
  } finally {
    Remove-Item -LiteralPath $work -Recurse -Force -ErrorAction SilentlyContinue
  }

  Set-UserPath $true
  $null = Run $exe @('--version')
  $started = $false
  if ($wasRunning) {
    $started = (Run $exe @('start')) -eq 0
  } elseif ($firstInstall) {
    # The first start in the background, as the package's own first start in a window: with no account yet, the
    # browser opens the admin pages' first-run page on this PC, where the owner's account is made (the banner names
    # it too, for a PC that opens no browser). A start that fails says why, and the install stands.
    $started = (Run $exe @('start', '--browser')) -eq 0
    if (-not $started) { Say (T not_started) }
  }
  Say ''
  Say (T next)
  # A server this install did not start (one stopped before an update, or a start that failed).
  if (-not $started) { Say (T next_start) }
  # The owner's account in this window instead of the browser's page (setup makes none where accounts are).
  if ($firstInstall) { Say (T next_admin) }
  # The song list by the one command every guide names for it (the admin pages' Song list is the other way).
  Say (T next_catalog)
  Say (T next_firewall)
  Say (T next_help)
  Say ((T program) -f $exe)
  if ($started) {
    # Last, the site's and the admin pages' addresses in the server's own words (its ports and reach as kept).
    # Their names in either language the server says them in.
    $names = '{0}|{1}|{2}|{3}' -f $words['players'][0], $words['admin_pages'][0], (Ko players), (Ko admin_pages)
    Lines $exe @('status') | Where-Object { $_ -match "^($names): " } | ForEach-Object { Say $_ }
  }
}

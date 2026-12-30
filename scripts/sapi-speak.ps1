# Read UTF-8 plain text on stdin and return 22.05 kHz mono 16-bit PCM on stdout.
param(
    [ValidateSet('male', 'female')]
    [string]$VoiceGender
)

$ErrorActionPreference = 'Stop'

try {
    $utf8 = [Text.UTF8Encoding]::new($false, $true)
    $reader = [IO.StreamReader]::new([Console]::OpenStandardInput(), $utf8)
    try {
        $text = $reader.ReadToEnd()
    } finally {
        $reader.Dispose()
    }

    $voice = New-Object -ComObject SAPI.SpVoice
    $attributes = 'Language=409' # U.S. English desktop voices
    if ($VoiceGender) { $attributes += ";Gender=$VoiceGender" }
    $voices = $voice.GetVoices($attributes)
    if ($voices.Count -eq 0) { exit 2 }
    $voice.Voice = $voices.Item(0)
    if ($VoiceGender -eq 'female') {
        $voice.Rate = -2
        $voice.Volume = 95
    } else {
        $voice.Rate = -1
        $voice.Volume = 75
    }
    $stream = New-Object -ComObject SAPI.SpMemoryStream
    $stream.Format.Type = 22 # SAFT22kHz16BitMono
    $voice.AllowAudioOutputFormatChangesOnNextSet = $false
    $voice.AudioOutputStream = $stream
    [void]$voice.Speak($text, 16) # SVSFIsNotXML: user text is never interpreted as markup.

    if ($stream.Format.Type -ne 22) { throw 'Unexpected voice format.' }
    $pcm = [byte[]]$stream.GetData()
    $output = [Console]::OpenStandardOutput()
    $output.Write($pcm, 0, $pcm.Length)
    $output.Flush()
} catch {
    [Console]::Error.WriteLine('Windows SAPI could not synthesize speech.')
    exit 1
}

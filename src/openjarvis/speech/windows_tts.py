"""Windows TTS backend — free, offline synthesis with the built-in voices.

Uses the Windows.Media.SpeechSynthesis API through Windows PowerShell, so it
needs no extra Python packages. Unlike the older SAPI interface, this API also
exposes the voices that ship as Windows language features, such as
"Microsoft Andika" (Indonesian).
"""

from __future__ import annotations

import base64
import io
import json
import os
import subprocess
import sys
import wave
from typing import Any, List

from openjarvis.core.registry import TTSRegistry
from openjarvis.speech.tts import TTSBackend, TTSResult

_DEFAULT_LANGUAGE = "id-ID"
_TIMEOUT_SECONDS = 120

_PRELUDE = r"""
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$null = [Windows.Media.SpeechSynthesis.SpeechSynthesizer,Windows.Media,ContentType=WindowsRuntime]
$voices = [Windows.Media.SpeechSynthesis.SpeechSynthesizer]::AllVoices
"""  # noqa: E501 - PowerShell 5.1 needs the type name on one line

_LIST_SCRIPT = (
    _PRELUDE
    + r"""
foreach ($v in $voices) { [Console]::Out.WriteLine($v.DisplayName) }
"""
)

# The request arrives as base64-encoded JSON on stdin, so the text is never
# parsed as PowerShell code and is unaffected by the console code page.
_SYNTH_SCRIPT = (
    _PRELUDE
    + r"""
$raw = [Convert]::FromBase64String([Console]::In.ReadToEnd().Trim())
$req = [Text.Encoding]::UTF8.GetString($raw) | ConvertFrom-Json
if ($req.voice) {
    $voice = $voices | Where-Object { $_.DisplayName -eq $req.voice } |
        Select-Object -First 1
    if (-not $voice) { throw "Windows voice not installed: $($req.voice)" }
} else {
    $voice = $voices | Where-Object { $_.Language -eq $req.language } |
        Select-Object -First 1
    if (-not $voice) { throw "No Windows voice for language: $($req.language)" }
}
$synth = New-Object Windows.Media.SpeechSynthesis.SpeechSynthesizer
$synth.Voice = $voice
$synth.Options.SpeakingRate = [double]$req.speed
$op = $synth.SynthesizeTextToStreamAsync($req.text)
$asTask = [System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
    $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and
    $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'
} | Select-Object -First 1
$streamType = [Windows.Media.SpeechSynthesis.SpeechSynthesisStream]
$task = $asTask.MakeGenericMethod($streamType).Invoke($null, @($op))
$stream = $task.GetAwaiter().GetResult()
$reader = [System.IO.WindowsRuntimeStreamExtensions]::AsStreamForRead($stream)
$buffer = New-Object System.IO.MemoryStream
$reader.CopyTo($buffer)
[Console]::Out.WriteLine($voice.DisplayName)
[Console]::Out.WriteLine([Convert]::ToBase64String($buffer.ToArray()))
"""
)


def _run_powershell(script: str, stdin: str = "") -> List[str]:
    """Run *script* in Windows PowerShell 5.1 and return its output lines."""
    if sys.platform != "win32":
        raise RuntimeError("Windows TTS is only available on Windows")
    # Absolute path: PowerShell 7 dropped this WinRT projection, and a bare
    # name could resolve to something else on PATH.
    exe = os.path.join(
        os.environ.get("SystemRoot", r"C:\Windows"),
        r"System32\WindowsPowerShell\v1.0\powershell.exe",
    )
    encoded = base64.b64encode(script.encode("utf-16-le")).decode("ascii")
    proc = subprocess.run(
        [exe, "-NoProfile", "-NonInteractive", "-EncodedCommand", encoded],
        input=stdin,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=_TIMEOUT_SECONDS,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    if proc.returncode != 0:
        raise RuntimeError(f"Windows TTS failed: {proc.stderr.strip()[:500]}")
    return [line.strip() for line in proc.stdout.splitlines() if line.strip()]


@TTSRegistry.register("windows")
class WindowsTTSBackend(TTSBackend):
    """Built-in Windows voices — local, free and offline."""

    backend_id = "windows"

    def synthesize(
        self,
        text: str,
        *,
        voice_id: str = "",
        speed: float = 1.0,
        output_format: str = "wav",
    ) -> TTSResult:
        # Windows only produces WAV; ``format`` on the result says so.
        request: dict[str, Any] = {
            "text": text,
            "voice": voice_id,
            "language": _DEFAULT_LANGUAGE,
            "speed": min(max(speed, 0.5), 6.0),  # range accepted by the API
        }
        payload = base64.b64encode(json.dumps(request).encode("utf-8"))
        lines = _run_powershell(_SYNTH_SCRIPT, payload.decode("ascii"))
        if len(lines) != 2:
            raise RuntimeError("Windows TTS returned no audio")
        voice, audio = lines[0], base64.b64decode(lines[1])

        with wave.open(io.BytesIO(audio)) as wav:
            sample_rate = wav.getframerate()
            duration = wav.getnframes() / sample_rate

        return TTSResult(
            audio=audio,
            format="wav",
            duration_seconds=duration,
            voice_id=voice,
            sample_rate=sample_rate,
            metadata={"backend": "windows"},
        )

    def available_voices(self) -> List[str]:
        return _run_powershell(_LIST_SCRIPT)

    def health(self) -> bool:
        if sys.platform != "win32":
            return False
        try:
            return bool(self.available_voices())
        except (OSError, RuntimeError, subprocess.SubprocessError):
            return False

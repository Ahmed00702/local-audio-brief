"""Produce a short, local brief about an audio excerpt."""

import argparse
from contextlib import redirect_stdout
import json
import os
from pathlib import Path
import subprocess
import sys
from threading import Event

import numpy as np


RATE = 16000
SECONDS = 8


def load_model(offline):
    # Set these before importing any dependency that reads the Hub settings.
    os.environ["HF_HUB_DISABLE_TELEMETRY"] = "1"
    os.environ["HF_HUB_DISABLE_IMPLICIT_TOKEN"] = "1"
    if offline:
        os.environ["HF_HUB_OFFLINE"] = "1"
        os.environ["TRANSFORMERS_OFFLINE"] = "1"

    import torch
    import torchaudio
    from msclap import CLAP

    class MemoryClapCap(CLAP):
        def read_audio(self, excerpt, resample=True):
            samples, rate = excerpt
            audio = torch.from_numpy(samples.copy()).unsqueeze(0)
            if resample and rate != self.args.sampling_rate:
                audio = torchaudio.functional.resample(audio, rate, self.args.sampling_rate)
                rate = self.args.sampling_rate
            return audio, rate

    torch.set_num_threads(min(4, os.cpu_count() or 1))
    with redirect_stdout(sys.stderr):
        return MemoryClapCap(version="clapcap", use_cuda=False)


def read_file(path, start):
    if sys.platform == "win32" and path.drive.startswith("\\\\"):
        raise ValueError("Use a file on a local drive.")
    if not path.is_file():
        raise ValueError("Choose an existing local audio or video file.")
    decoded = subprocess.run(
        [
            "ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error",
            "-protocol_whitelist", "file,pipe", "-ss", str(start), "-i", str(path),
            "-map", "0:a:0", "-t", str(SECONDS), "-ac", "1", "-ar", str(RATE),
            "-f", "f32le", "pipe:1",
        ],
        capture_output=True,
        timeout=45,
        check=False,
    )
    if decoded.returncode or not decoded.stdout:
        raise RuntimeError("FFmpeg could not decode audio at that offset.")
    return np.frombuffer(decoded.stdout, dtype="<f4"), RATE


def listen():
    if sys.platform != "win32":
        raise RuntimeError("Live playback capture requires Windows. Use the file command.")

    import pyaudiowpatch as audio

    with audio.PyAudio() as host:
        device = host.get_default_wasapi_loopback()
        if not device["isLoopbackDevice"]:
            raise RuntimeError("The default playback loopback device is unavailable.")
        rate = int(device["defaultSampleRate"])
        channels = int(device["maxInputChannels"])
        limit = rate * channels * 4 * SECONDS
        pcm = bytearray()
        ended = Event()
        statuses = []

        def collect(data, _frames, _time, status):
            if status:
                statuses.append(status)
            pcm.extend(data[:limit - len(pcm)])
            if len(pcm) >= limit:
                ended.set()
                return None, audio.paComplete
            return None, audio.paContinue

        print(
            f"LISTENING TO WINDOWS PLAYBACK for up to {SECONDS} seconds. Ctrl+C cancels.",
            file=sys.stderr, flush=True,
        )
        try:
            with host.open(
                format=audio.paFloat32, channels=channels, rate=rate, input=True,
                input_device_index=device["index"], frames_per_buffer=512,
                stream_callback=collect,
            ):
                ended.wait(SECONDS + 1)
        finally:
            print("PLAYBACK CAPTURE STOPPED.", file=sys.stderr, flush=True)

    if statuses:
        raise RuntimeError("The playback stream dropped samples. Try again.")
    if not pcm:
        return np.empty(0, dtype=np.float32), rate
    return np.frombuffer(pcm, dtype="<f4").reshape(-1, channels).mean(axis=1), rate


def summarize(samples, rate, measurements_only):
    import librosa

    samples = np.nan_to_num(samples, nan=0, posinf=0, neginf=0)
    peak = float(np.max(np.abs(samples), initial=0))
    rms = float(np.sqrt(np.mean(np.square(samples, dtype=np.float64)))) if samples.size else 0
    result = {
        "sampleSeconds": round(len(samples) / rate, 3),
        "signalStatus": "no_samples" if not samples.size else "near_silence" if rms < 0.0005 else "audible",
        "rms": round(rms, 6),
        "peak": round(peak, 6),
        "samplesAtOrAboveFullScale": int(np.count_nonzero(np.abs(samples) >= 1)),
        "trends": None,
        "description": None,
    }
    if len(samples) >= rate and result["signalStatus"] == "audible":
        hop = rate // 4
        frame = hop * 2
        levels = librosa.feature.rms(y=samples, frame_length=frame, hop_length=hop)[0]
        centroids = librosa.feature.spectral_centroid(
            y=samples, sr=rate, n_fft=frame, hop_length=hop
        )[0]
        onsets = librosa.onset.onset_strength(y=samples, sr=rate, hop_length=hop)
        width = min(8, len(levels) // 2)
        early = max(1e-6, float(np.median(levels[:width])))
        late = max(1e-6, float(np.median(levels[-width:])))
        result["trends"] = {
            "levelChangeDb": round(float(20 * np.log10(late / early)), 1),
            "spectralCentroidChangeHz": round(float(
                np.median(centroids[-width:]) - np.median(centroids[:width])
            )),
            "onsetActivityCount": int(np.count_nonzero(onsets > max(0.5, np.median(onsets) * 2))),
        }
    if not measurements_only and len(samples) >= rate and result["signalStatus"] == "audible":
        model = load_model(offline=True)
        # ClapCap expects seven seconds. Giving it the latest seven avoids a random crop.
        with redirect_stdout(sys.stderr):
            caption, = model.generate_caption([(samples[-7 * rate:], rate)])
        result["description"] = caption.strip() or None
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_subparsers(dest="mode", required=True)
    modes.add_parser("setup-model", help="download public model assets before analysis")
    live = modes.add_parser("listen", help="sample default Windows playback on demand")
    file = modes.add_parser("file", help="sample a local audio or video file")
    file.add_argument("path", type=Path)
    file.add_argument("--at", type=float, default=0, help="start offset in seconds")
    for mode in (live, file):
        mode.add_argument("--measurements-only", action="store_true")

    args = parser.parse_args()
    if args.mode == "setup-model":
        load_model(offline=False)
        print("ClapCap and GPT-2 model assets are ready.")
        return

    if args.mode == "file":
        if not np.isfinite(args.at) or args.at < 0:
            parser.error("--at must be a finite, nonnegative number.")
        samples, rate = read_file(args.path.resolve(), args.at)
        source = {"kind": "local_file", "startSeconds": args.at}
    else:
        samples, rate = listen()
        source = {"kind": "default_windows_playback"}

    result = summarize(samples, rate, args.measurements_only)
    print(json.dumps({
        "schemaVersion": 1,
        "source": source,
        **result,
        "descriptionModel": "Microsoft ClapCap" if result["description"] else None,
        "uncertainty": "Captions are estimates. Signal trends do not identify their causes.",
    }, allow_nan=False))


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("Cancelled.", file=sys.stderr)
        sys.exit(130)
    except (ImportError, OSError, RuntimeError, ValueError, subprocess.TimeoutExpired) as exc:
        print(f"Audio brief failed: {exc}", file=sys.stderr)
        sys.exit(1)

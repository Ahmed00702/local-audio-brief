# Local Audio Brief

Give an AI assistant context about what is playing on your PC. Sample up to eight seconds, run sound captioning and signal analysis on the PC, then review the resulting JSON before deciding whether to share it.

## Why I built it

While reviewing a game, I wanted an assistant to have some of the context I get from hearing the scene. A screen can show a hallway and an open door. The sound can suggest footsteps, a mechanical hum, or a sudden change in activity. If the assistant only sees the screen, it can miss the timing that makes the moment work.

My approach separates the audio from the information I want to share. The PC handles the sensitive input and returns a short description plus a few measurements. The assistant can use the description as a clue about what happened and the measurements to ask when it changed. An increase in level could come from a score, dialogue, or a sound effect. Keeping those two kinds of evidence distinct makes it easier to spot an overconfident interpretation.

## Quick start

Use Python 3.12 on 64-bit Windows. Install [FFmpeg](https://ffmpeg.org/download.html) and put it on PATH for local-file analysis. Live listening uses Windows WASAPI.

```powershell
git clone https://github.com/Ahmed00702/local-audio-brief.git
cd local-audio-brief
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install torch==2.11.0 torchaudio==2.11.0 --index-url https://download.pytorch.org/whl/cpu
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe audio_brief.py setup-model
```

The setup command downloads the public ClapCap checkpoint and GPT-2 assets and loads them once to verify the cache. Allow several GB of disk space and RAM for CPU inference. It takes no audio input. Subsequent analysis uses Hugging Face offline mode.

Play audio through your default Windows output and run:

```powershell
.\.venv\Scripts\python.exe audio_brief.py listen
```

To sample the first audio track of a local file at a known moment:

```powershell
.\.venv\Scripts\python.exe audio_brief.py file .\example.mp4 --at 42
```

Add `--measurements-only` to either command to skip caption generation and model setup.

## What the command returns

- **Description** is a local model's estimate of audible events. Inspect the caption before sharing it.
- **RMS and peak** are linear sample levels after downmix. The full-scale sample count is a signal check. These values do not establish source clipping or perceived loudness.
- **Trends** describe how the level and spectral centroid shift from early to late in the excerpt, plus a rough onset activity count.
- **Signal status** distinguishes audible audio, near silence, and an empty capture. Measurement-only results, quiet excerpts, and excerpts under one second have a null description.

The trend measurements cover the sampled excerpt. ClapCap uses an eight-second sample's final seven seconds. Shorter excerpts follow the model's built-in padding behavior.

For a reproducible example, generate a tone and analyze it locally:

```powershell
ffmpeg -f lavfi -i "sine=frequency=440:duration=8" tone.wav
.\.venv\Scripts\python.exe audio_brief.py file .\tone.wav
```

In one run, ClapCap returned “A high pitched beep” and the measured RMS was approximately 0.088. The model's wording can vary.

## Privacy boundary

The live command opens the loopback of the **default playback device** and closes it before model inference. Any app playing through that device may be audible, including calls and notifications. The command shows capture status in the terminal and Ctrl+C cancels it. It has no microphone, screen capture, background recorder, telemetry integration, transcription pipeline, or automatic upload. The file command reads only a user-selected local input, uses FFmpeg with network protocols disabled, and receives decoded samples through a local pipe.

Raw samples stay in process memory and the program creates no audio files. Stdout contains JSON summaries, with no source filename or device name. You decide whether to pass that JSON to an assistant. A caption can still convey sensitive context, and a program you pipe the JSON into can store or transmit the text. Local inference reduces exposure of the original audio. It does not make a shared caption private or guarantee protection against an operating system memory dump.

## Credits

- **Microsoft Research's CLAP and ClapCap** provide the audio encoder and captioning model. The hosted checkpoint carries the Microsoft Public License. See the [upstream implementation and citations](https://github.com/microsoft/CLAP) and the [checkpoint model card](https://huggingface.co/microsoft/msclap).
- **OpenAI GPT-2** is used inside ClapCap. See the [GPT-2 model card](https://huggingface.co/openai-community/gpt2) and the [ClapCap paper by Deshmukh and colleagues](https://arxiv.org/abs/2309.07372).
- **librosa** provides signal features, **PyAudioWPatch and PortAudio** provide Windows playback loopback, and **FFmpeg** decodes local files. See [librosa](https://librosa.org/), [PyAudioWPatch](https://github.com/s0d3s/PyAudioWPatch), [PortAudio](https://www.portaudio.com/), and [FFmpeg](https://ffmpeg.org/).

The MIT license in this repository covers the standalone project code. The dependencies and downloaded model assets retain their own licenses. No model weights are bundled.

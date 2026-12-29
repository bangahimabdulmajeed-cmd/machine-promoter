# Hardware‑Accelerated FFmpeg Command Template

This document provides a reusable command‑line template that works on both the
Windows desktop version of **MoneyPrinterTurbo** and the Android **MachinePromoter**
codebase. Replace the placeholders (`<INPUT>`, `<OUTPUT>`, etc.) with the actual
paths or values required by your workflow.

---

## Basic (software) rendering

```bash
ffmpeg -y -i "<INPUT>" <EXTRA_ARGS> "<OUTPUT>"
```

* `-y` – overwrite existing output files without prompting.
* `<EXTRA_ARGS>` – any additional filters, codecs, or stream‑mapping options.

---

## CUDA (NVIDIA) acceleration (Windows & Linux)

```bash
ffmpeg -y -hwaccel cuda -i "<INPUT>" \
    -c:v h264_nvenc -preset fast <EXTRA_ARGS> "<OUTPUT>"
```

* `-hwaccel cuda` enables GPU‑based decoding.
* `-c:v h264_nvenc` tells FFmpeg to use the NVIDIA encoder.
* Adjust `-preset` (`slow`, `medium`, `fast`, `hp`, `hq`) for quality vs.
  speed trade‑offs.

---

## Quick Sync Video (Intel QSV) – Windows only

```bash
ffmpeg -y -hwaccel qsv -i "<INPUT>" \
    -c:v h264_qsv -preset veryfast <EXTRA_ARGS> "<OUTPUT>"
```

* Requires the Intel Media SDK drivers.

---

## VAAPI (Linux) – AMD / Intel GPUs

```bash
ffmpeg -y -hwaccel vaapi -hwaccel_device /dev/dri/renderD128 \
    -i "<INPUT>" -c:v h264_vaapi -qp 23 <EXTRA_ARGS> "<OUTPUT>"
```

* `-hwaccel_device` points to the render node. Use `ls /dev/dri` to find the
  appropriate device.

---

## Adding a voice‑over track (used by both projects)

Assuming you have a generated WAV file `voice.wav` and want to mux it with the
original video while preserving the original audio (if any):

```bash
ffmpeg -y -i "<INPUT>" -i "voice.wav" \
    -filter_complex "[0:a][1:a]amerge=inputs=2[a]" \
    -map 0:v -map "[a]" -c:v copy -c:a aac -b:a 192k "<OUTPUT>"
```

* `amerge` mixes the two audio streams; adjust `-b:a` for desired bitrate.
* `-c:v copy` avoids re‑encoding the video when only audio changes.

---

## Tips for Consistency

* **Path quoting** – always wrap Windows paths in double quotes to handle spaces.
* **Batch processing** – you can wrap the template in a loop (PowerShell, Bash,
  or a small Python script) to process a directory of source clips.
* **Performance** – when possible, keep the video stream in the same codec as the
  source (`-c:v copy`) and only re‑encode audio. This dramatically reduces CPU
  load.

---

Feel free to copy this markdown into your repository's `docs/` folder and adapt
the placeholders for your specific pipelines.


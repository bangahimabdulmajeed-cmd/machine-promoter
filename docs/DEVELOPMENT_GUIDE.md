# Development Guide for MoneyPrinterTurbo & MachinePromoter

This guide is intended for a senior‑level developer who has just been hired to
take ownership of the two video‑generation projects bundled in the repository:

* **MoneyPrinterTurbo** – a Windows‑only Streamlit front‑end that drives a Python
  pipeline using FFmpeg and various LLM providers.
* **MachinePromoter** – an Android app written in Kotlin that performs similar
  tasks (caption extraction, voice‑over generation, video muxing) on‑device.

The goal is to unify the core video‑processing logic, improve performance, and
make the codebase easy to extend (new voices, AI models, UI themes).

---

## 1. Repository Layout

```
. 
├─ MoneyPrinterTurbo/                 # Python/Streamlit source
│   └─ webui/                        # Streamlit UI files (Main.py, styles.css)
├─ MachinePromoter-Android-Fixed (2).zip  # Extracted Android source (see temp_extracted)
├─ shared_lib/                       # New C++ wrapper for FFmpeg (cross‑platform core)
│   ├─ ffmpeg_wrapper.cpp
│   └─ CMakeLists.txt
├─ docs/                             # Documentation (this guide, FFmpeg template)
│   ├─ FFMPEG_COMMAND_TEMPLATE.md
│   └─ DEVELOPMENT_GUIDE.md
├─ start.bat / api.bat / update.bat   # Windows launch scripts
└─ ...
```

The Android source lives under a temporary extraction directory (`temp_extracted`).
When committing changes, move the `app` folder to a proper `MachinePromoter/`
directory and delete the temporary folder.

---

## 2. Adding New Voices

Both platforms expose a **voice list** that populates a UI spinner:

* **MoneyPrinterTurbo** – the list is built from the configuration keys
  `voice.VOXCPM_DEFAULT_VOICE` and any remote provider (`chatterbox`, `kokoro`).
* **MachinePromoter** – the Kotlin constant `voices` in `MainActivity.kt`.

### Steps
1. **Define the voice in the config** (for the Python side):
   ```toml
   [voxcpm]
   voice = "my_new_voice"
   ```
   Ensure the provider you use (e.g., VOXCPM, ElevenLabs) supports the voice ID.
2. **Add the entry to the Kotlin list** in `MainActivity.kt`:
   ```kotlin
   private val voices = listOf("Kore", "Puck", "Charon", "Fenrir", "Zephyr", "MyNewVoice")
   ```
3. **Update any UI default** – the Streamlit UI defaults are defined in
   `DEFAULT_VOXCPM_VOICE` (Python) and the spinner’s adapter (Android).
4. **Test** – run the desktop app, select the new voice and generate a video;
   on Android, choose the new entry from the spinner and verify the voice‑over
   is synthesized.

---

## 3. Swapping the AI Model (LLM Provider)

The Streamlit app abstracts LLM providers behind `app.models.llm_provider`. To
swap the model:

1. Locate the provider registry in `app/models/llm_provider.py`. Add a new entry
   (or modify an existing one) with the desired endpoint URL and model ID.
2. Update the default constants in `Main.py` (lines ~107‑112) – e.g.,
   `DEFAULT_CHATTERBOX_MODEL` or `DEFAULT_KOKORO_MODEL`.
3. For the Android side, the model is selected via the UI spinner populated
   from the `voices` list; the actual generation happens in `CaptionEngine`
   (which calls a remote service). Adjust the endpoint URL in the Kotlin
   networking layer (`CaptionEngine` or a helper class) accordingly.

---

## 4. Theming the UI

### Streamlit (Desktop)
* Styles are loaded from `webui/styles.css`. To change colours, fonts, or layout
  edit that file. The CSS is injected at runtime (see `style_file.read_text`).
* For dark/light mode toggles, add a Streamlit checkbox and switch the CSS class
  on the root container.

### Android
* Themes are defined in `app/src/main/res/values/themes.xml`. Create a new
  style or modify the existing `Theme.MachinePromoter`.
* If you want runtime theme switching, expose a setting in `SettingsActivity`
  and call `AppCompatDelegate.setDefaultNightMode()` based on the user's
  choice.

---

## 5. Building the Shared C++ Core

The `shared_lib` folder contains a minimal wrapper that builds with CMake. It
provides `build_ffmpeg_command` and `run_ffmpeg` which can be called from the
Python side via `ctypes` or from Kotlin using the JNI bridge.

### Build Steps (Windows)
```powershell
cd shared_lib
cmake -G "Visual Studio 17 2022" -A x64 .
cmake --build . --config Release
```
The resulting `ffmpeg_wrapper.exe` will be placed in the build output directory.

### Build Steps (Linux/macOS)
```bash
cd shared_lib
cmake -DCMAKE_BUILD_TYPE=Release .
make
```

### Integration
* **Python** – load with `ctypes.CDLL("./ffmpeg_wrapper")` and call the
  exported `build_ffmpeg_command` (expose a C API with `extern "C"` if you need
  a stable ABI).
* **Kotlin** – create a JNI wrapper (`System.loadLibrary("ffmpeg_wrapper")`) and
  declare native methods matching the C++ signatures.

---

## 6. Performance Checklist

| Item                              | Recommended Action                              |
|-----------------------------------|-------------------------------------------------|
| Hardware‑accelerated encoding      | Use the CUDA/QSV/VAAPI templates in `FFMPEG_COMMAND_TEMPLATE.md`.
| Parallel caption & voice generation| Off‑load LLM calls to a thread pool (`concurrent.futures`).
| Disk I/O                           | Store temporary WAV files in `filesDir` (Android) or a temp folder on Windows.
| Re‑use intermediate results        | Cache generated voice‑overs keyed by script hash.

---

## 7. Testing & CI

* Add unit tests for the C++ wrapper using GoogleTest.
* In the Python repo, use `pytest` to cover `video` service functions.
* For Android, add instrumentation tests (`androidTest`) that verify the
  `VideoProcessor.makeVoiceoverWav` and `muxVoiceover` pipelines.
* Set up GitHub Actions to run the Python tests, build the C++ library on
  Windows/Linux, and execute the Android Gradle build on the `ubuntu-latest`
  runner.

---

## 8. Next Steps for the New Senior Developer

1. **Run the existing apps** to verify the current workflow works on your
   machine (Windows: double‑click `start.bat`; Android: open the project in
   Android Studio and run on an emulator).
2. **Implement the shared core** – replace direct FFmpeg system calls in both
   codebases with calls to the C++ wrapper.
3. **Introduce hardware acceleration** by default, falling back to software if
   the runtime reports missing GPU drivers.
4. **Commit the new `shared_lib` directory** and update the build scripts for
   both platforms.
5. **Document any breaking changes** in this guide and bump the version in the
   repository’s `README`.

Happy hacking! 🚀


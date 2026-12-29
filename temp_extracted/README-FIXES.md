# MachinePromoter Android Studio Bundle (Fixed & Upgraded)

## Important Security Action
Your previously uploaded `CaptionEngine.kt` and `ElevenLabsClient.kt` contained live API keys directly in source code.
1. **Rotate both keys immediately** in your Groq and ElevenLabs dashboards.
2. This fixed bundle contains **ZERO secret API keys**. All AI video frame analysis, captions, scripts, and studio voiceovers run securely through your server at:
   `https://ais-dev-kjralijigjil6r2abbtvwm-801392558666.europe-west1.run.app`

## Every Bug Fixed From Your Uploaded Project
1. **gradle.properties**: Removed 4 duplicate `org.gradle.java.home` entries including the conflicting **JDK 25** override.
2. **.gitignore**: Properly ignores `local.properties`, `.gradle/`, `build/`, `app/build/`, keystores, and IDE caches.
3. **CaptionEngine.kt**: Removed hardcoded Groq key; now calls server-side `/api/analyze-video` using REAL video keyframes extracted from your clip + Ghana WhatsApp footer (`https://wa.me/233273957567 or 0257903369`).
4. **Voiceover Studio**: Replaced robotic Android TTS default with natural 24kHz studio WAV voiceovers from `/api/voiceover` (with automatic offline Android TTS fallback if you have no internet).
5. **BatchActivity.kt**: Fixed the bug where every video was named `batch_1798314804_0` instead of the real filename, and fixed `btnGenerateAll` so it populates **both** caption AND voiceover script.
6. **VideoProcessor.kt**:
   - Fixed sideways portrait video bug by calling `muxer.setOrientationHint(rotation)`.
   - Removed the shared static `ttsRef` race condition so parallel WorkManager jobs never collide.
   - Kept your great **HEVC/H.265 -> H.264 auto-converter** intact!
7. **VideoWorker.kt**: Replaced blocking `CountDownLatch` calls with clean suspend coroutines + unique UUID filenames + progress notifications.
8. **DraftQueueActivity.kt**: Added direct **WhatsApp Business**, **TikTok**, and **Facebook** share buttons, graceful missing-file alerts, and smooth `DiffUtil` ListAdapter updates.
9. **MainActivity.kt**: Added **GHS Price** field, inline **Video Preview**, **Voice Picker** (Kore, Puck, Charon, Fenrir, Zephyr), and **DiffUtil** Saved Machines list.

## How to Open in Android Studio
1. Extract this ZIP into a new folder (e.g. `C:\Users\user\AndroidStudioProjects\MachinePromoter`).
2. **File > Open** -> select the folder.
3. Verify **Settings > Build Tools > Gradle > Gradle JDK** is set to **jbr-17**.
4. Let Gradle Sync complete (Android Studio recreates `local.properties` automatically).
5. Click Run on your phone (Itel P663L or emulator).

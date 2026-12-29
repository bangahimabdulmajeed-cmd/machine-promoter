package com.machinepromoter

import android.content.Context
import android.media.MediaCodec
import android.media.MediaCodecInfo
import android.media.MediaExtractor
import android.media.MediaFormat
import android.media.MediaMuxer
import android.net.Uri
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.speech.tts.TextToSpeech
import android.speech.tts.UtteranceProgressListener
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.suspendCancellableCoroutine
import kotlinx.coroutines.withContext
import java.io.File
import java.nio.ByteBuffer
import java.util.Locale
import java.util.UUID
import kotlin.coroutines.resume

object VideoProcessor {

    @Volatile var lastError: String = ""
        private set

    /**
     * Thread-safe studio voiceover generation:
     * 1) Calls your server-side Gemini TTS endpoint for natural human WAV audio.
     * 2) Falls back cleanly to local Android TTS on the main Looper when offline.
     */
    suspend fun makeVoiceoverWav(
        context: Context,
        script: String,
        voice: String,
        outFile: File
    ): Boolean = withContext(Dispatchers.IO) {
        lastError = ""
        val studioOk = CaptionEngine.downloadVoiceoverWav(script, voice, outFile)
        if (studioOk) return@withContext true

        // Offline fallback with local (non-static) TextToSpeech created on main Looper
        makeOfflineTtsWav(context, script, outFile)
    }

    private suspend fun makeOfflineTtsWav(
        context: Context,
        script: String,
        outFile: File
    ): Boolean = suspendCancellableCoroutine { cont ->
        val mainHandler = Handler(Looper.getMainLooper())
        mainHandler.post {
            var localTts: TextToSpeech? = null
            val uttId = "vo_${UUID.randomUUID()}"
            localTts = TextToSpeech(context.applicationContext) { status ->
                if (status != TextToSpeech.SUCCESS) {
                    lastError = "Offline TTS init failed ($status)"
                    if (cont.isActive) cont.resume(false)
                    return@TextToSpeech
                }
                localTts?.language = Locale.ENGLISH
                localTts?.setSpeechRate(0.95f)
                localTts?.setOnUtteranceProgressListener(object : UtteranceProgressListener() {
                    override fun onStart(utteranceId: String?) {}
                    override fun onDone(utteranceId: String?) {
                        localTts?.shutdown()
                        val ok = outFile.exists() && outFile.length() > 44L
                        if (!ok) lastError = "Offline TTS wrote empty WAV"
                        if (cont.isActive) cont.resume(ok)
                    }
                    @Deprecated("Deprecated in Java")
                    override fun onError(utteranceId: String?) {
                        localTts?.shutdown()
                        lastError = "Offline TTS error ($utteranceId)"
                        if (cont.isActive) cont.resume(false)
                    }
                })
                localTts?.synthesizeToFile(script, Bundle(), outFile, uttId)
            }
            cont.invokeOnCancellation {
                mainHandler.post {
                    try { localTts?.stop() } catch (_: Exception) {}
                    try { localTts?.shutdown() } catch (_: Exception) {}
                }
            }
        }
    }

    suspend fun muxVoiceover(
        context: Context,
        videoUri: Uri,
        audioFile: File,
        outFile: File
    ): Boolean = withContext(Dispatchers.IO) {
        lastError = ""
        var videoExtractor: MediaExtractor? = null
        var encoder: MediaCodec? = null
        var muxer: MediaMuxer? = null
        var tempConverted: File? = null

        try {
            if (!audioFile.exists() || audioFile.length() == 0L) {
                lastError = "Audio file is missing or empty"
                return@withContext false
            }

            val wavInfo = AudioProcessor.readWavInfo(audioFile)
                ?: run { lastError = "Invalid WAV file"; return@withContext false }
            val pcm = AudioProcessor.extractPcm(audioFile)
                ?: run { lastError = "Could not extract PCM audio"; return@withContext false }

            var extractor = MediaExtractor().also { it.setDataSource(context, videoUri, null) }
            var videoTrackIndex = findVideoTrack(extractor)
            if (videoTrackIndex < 0) {
                extractor.release()
                lastError = "No video track found"
                return@withContext false
            }

            var videoFormat = extractor.getTrackFormat(videoTrackIndex)
            var videoMime = videoFormat.getString(MediaFormat.KEY_MIME) ?: ""
            val rotation = if (videoFormat.containsKey(MediaFormat.KEY_ROTATION))
                videoFormat.getInteger(MediaFormat.KEY_ROTATION) else 0

            if (videoMime.contains("hevc", true) || videoMime.contains("h265", true) || videoMime.contains("265", true)) {
                extractor.release()
                val converted = File(outFile.parentFile, "h264_${UUID.randomUUID()}.mp4")
                if (!convertHevcToH264(context, videoUri, converted)) {
                    lastError = "H.265 convert failed: $lastError"
                    return@withContext false
                }
                tempConverted = converted
                extractor = MediaExtractor().also { it.setDataSource(converted.absolutePath) }
                videoTrackIndex = findVideoTrack(extractor)
                if (videoTrackIndex < 0) {
                    extractor.release()
                    lastError = "Converted video has no video track"
                    return@withContext false
                }
                videoFormat = extractor.getTrackFormat(videoTrackIndex)
            }

            videoExtractor = extractor
            videoExtractor.selectTrack(videoTrackIndex)

            val sampleRate = wavInfo.sampleRate.coerceIn(8_000, 48_000)
            val channelCount = wavInfo.channels.coerceIn(1, 2)

            val audioFormat = MediaFormat.createAudioFormat(
                MediaFormat.MIMETYPE_AUDIO_AAC, sampleRate, channelCount
            ).apply {
                setInteger(MediaFormat.KEY_AAC_PROFILE, MediaCodecInfo.CodecProfileLevel.AACObjectLC)
                setInteger(MediaFormat.KEY_BIT_RATE, 128_000)
                setInteger(MediaFormat.KEY_MAX_INPUT_SIZE, 16_384)
            }

            encoder = MediaCodec.createEncoderByType(MediaFormat.MIMETYPE_AUDIO_AAC)
            encoder.configure(audioFormat, null, null, MediaCodec.CONFIGURE_FLAG_ENCODE)
            encoder.start()

            outFile.parentFile?.mkdirs()
            if (outFile.exists()) outFile.delete()

            muxer = MediaMuxer(outFile.absolutePath, MediaMuxer.OutputFormat.MUXER_OUTPUT_MPEG_4)
            // FIXED: Preserve portrait/landscape rotation hint so videos never export sideways
            if (rotation != 0) {
                try { muxer.setOrientationHint(rotation) } catch (_: Exception) {}
            }

            val videoMuxerTrack = muxer.addTrack(videoFormat)
            var audioMuxerTrack = -1
            var muxerStarted = false
            var inputEnded = false
            var outputEnded = false
            var pcmOffset = 0

            val bufferInfo = MediaCodec.BufferInfo()
            val bytesPerSample = (wavInfo.bitsPerSample / 8).coerceAtLeast(1)
            val bytesPerFrame = (wavInfo.channels * bytesPerSample).coerceAtLeast(1)

            while (!outputEnded) {
                if (!inputEnded) {
                    val inputIndex = encoder.dequeueInputBuffer(10_000)
                    if (inputIndex >= 0) {
                        val inputBuffer = encoder.getInputBuffer(inputIndex)!!
                        inputBuffer.clear()
                        val remaining = pcm.size - pcmOffset
                        if (remaining > 0) {
                            val bytesToWrite = minOf(remaining, inputBuffer.remaining())
                            inputBuffer.put(pcm, pcmOffset, bytesToWrite)
                            val ptsUs = (pcmOffset.toLong() / bytesPerFrame) * 1_000_000L / sampleRate.toLong()
                            encoder.queueInputBuffer(inputIndex, 0, bytesToWrite, ptsUs, 0)
                            pcmOffset += bytesToWrite
                        } else {
                            encoder.queueInputBuffer(inputIndex, 0, 0, 0, MediaCodec.BUFFER_FLAG_END_OF_STREAM)
                            inputEnded = true
                        }
                    }
                }

                val outputIndex = encoder.dequeueOutputBuffer(bufferInfo, 10_000)
                when {
                    outputIndex == MediaCodec.INFO_OUTPUT_FORMAT_CHANGED -> {
                        audioMuxerTrack = muxer.addTrack(encoder.outputFormat)
                        muxer.start()
                        muxerStarted = true
                    }
                    outputIndex >= 0 -> {
                        val encodedBuffer = encoder.getOutputBuffer(outputIndex)
                        val isCodecConfig = (bufferInfo.flags and MediaCodec.BUFFER_FLAG_CODEC_CONFIG) != 0
                        if (encodedBuffer != null && bufferInfo.size > 0 && muxerStarted && !isCodecConfig) {
                            encodedBuffer.position(bufferInfo.offset)
                            encodedBuffer.limit(bufferInfo.offset + bufferInfo.size)
                            muxer.writeSampleData(audioMuxerTrack, encodedBuffer, bufferInfo)
                        }
                        if (bufferInfo.flags and MediaCodec.BUFFER_FLAG_END_OF_STREAM != 0) {
                            outputEnded = true
                        }
                        encoder.releaseOutputBuffer(outputIndex, false)
                    }
                }
            }

            if (!muxerStarted) {
                lastError = "AAC encoder produced no output format"
                return@withContext false
            }

            copyVideoSamples(videoExtractor, muxer, videoMuxerTrack)
            true
        } catch (e: Exception) {
            lastError = "${e.javaClass.simpleName}: ${e.message ?: "unknown error"}"
            false
        } finally {
            try { encoder?.stop() } catch (_: Exception) {}
            try { encoder?.release() } catch (_: Exception) {}
            try { videoExtractor?.release() } catch (_: Exception) {}
            try { muxer?.stop() } catch (_: Exception) {}
            try { muxer?.release() } catch (_: Exception) {}
            try { tempConverted?.delete() } catch (_: Exception) {}
        }
    }

    private fun convertHevcToH264(context: Context, inputUri: Uri, outputFile: File): Boolean {
        var extractor: MediaExtractor? = null
        var decoder: MediaCodec? = null
        var encoder: MediaCodec? = null
        var muxer: MediaMuxer? = null
        try {
            extractor = MediaExtractor().apply { setDataSource(context, inputUri, null) }
            val inTrack = findVideoTrack(extractor)
            if (inTrack < 0) return false
            val inFormat = extractor.getTrackFormat(inTrack)
            extractor.selectTrack(inTrack)
            val inW = inFormat.getInteger(MediaFormat.KEY_WIDTH)
            val inH = inFormat.getInteger(MediaFormat.KEY_HEIGHT)
            val inMime = inFormat.getString(MediaFormat.KEY_MIME)!!
            val fps = (if (inFormat.containsKey(MediaFormat.KEY_FRAME_RATE)) inFormat.getInteger(MediaFormat.KEY_FRAME_RATE) else 30).coerceIn(15, 30)

            var configured = false
            for ((maxW, maxH) in listOf(1280 to 720, 854 to 480)) {
                val scale = minOf(maxW.toFloat() / inW, maxH.toFloat() / inH, 1f)
                val outW = (inW * scale).toInt().let { it - (it % 2) }.coerceAtLeast(16)
                val outH = (inH * scale).toInt().let { it - (it % 2) }.coerceAtLeast(16)
                try {
                    val outFormat = MediaFormat.createVideoFormat("video/avc", outW, outH).apply {
                        setInteger(MediaFormat.KEY_BIT_RATE, 2_000_000)
                        setInteger(MediaFormat.KEY_FRAME_RATE, fps)
                        setInteger(MediaFormat.KEY_I_FRAME_INTERVAL, 1)
                        setInteger(MediaFormat.KEY_COLOR_FORMAT, MediaCodecInfo.CodecCapabilities.COLOR_FormatSurface)
                    }
                    encoder = MediaCodec.createEncoderByType("video/avc")
                    encoder.configure(outFormat, null, null, MediaCodec.CONFIGURE_FLAG_ENCODE)
                    configured = true
                    break
                } catch (_: Exception) {
                    try { encoder?.release() } catch (_: Exception) {}
                    encoder = null
                }
            }
            if (!configured || encoder == null) return false

            val inputSurface = encoder.createInputSurface()
            encoder.start()
            decoder = MediaCodec.createDecoderByType(inMime)
            decoder.configure(inFormat, inputSurface, null, 0)
            decoder.start()

            muxer = MediaMuxer(outputFile.absolutePath, MediaMuxer.OutputFormat.MUXER_OUTPUT_MPEG_4)
            val info = MediaCodec.BufferInfo()
            var outTrack = -1
            var muxerStarted = false
            var decInDone = false
            var decOutDone = false
            var encOutDone = false
            var encEosQueued = false
            val start = System.currentTimeMillis()

            while (!encOutDone && System.currentTimeMillis() - start < 90_000L) {
                if (!decInDone) {
                    val idx = decoder.dequeueInputBuffer(10_000)
                    if (idx >= 0) {
                        val buf = decoder.getInputBuffer(idx)!!
                        val sz = extractor.readSampleData(buf, 0)
                        if (sz < 0) {
                            decoder.queueInputBuffer(idx, 0, 0, 0, MediaCodec.BUFFER_FLAG_END_OF_STREAM)
                            decInDone = true
                        } else {
                            decoder.queueInputBuffer(idx, 0, sz, extractor.sampleTime, 0)
                            extractor.advance()
                        }
                    }
                }
                val dOut = decoder.dequeueOutputBuffer(info, 10_000)
                if (dOut >= 0) {
                    if (info.size > 0) {
                        decoder.releaseOutputBuffer(dOut, info.presentationTimeUs * 1000L)
                    } else {
                        decoder.releaseOutputBuffer(dOut, false)
                    }
                    if (info.flags and MediaCodec.BUFFER_FLAG_END_OF_STREAM != 0) decOutDone = true
                }
                if (decOutDone && !encEosQueued) {
                    val eIdx = encoder.dequeueInputBuffer(10_000)
                    if (eIdx >= 0) {
                        encoder.queueInputBuffer(eIdx, 0, 0, 0, MediaCodec.BUFFER_FLAG_END_OF_STREAM)
                        encEosQueued = true
                    }
                }
                val eOut = encoder.dequeueOutputBuffer(info, 10_000)
                when {
                    eOut == MediaCodec.INFO_OUTPUT_FORMAT_CHANGED -> {
                        outTrack = muxer.addTrack(encoder.outputFormat)
                        muxer.start()
                        muxerStarted = true
                    }
                    eOut >= 0 -> {
                        val encBuf = encoder.getOutputBuffer(eOut)!!
                        val isCfg = (info.flags and MediaCodec.BUFFER_FLAG_CODEC_CONFIG) != 0
                        if (muxerStarted && info.size > 0 && !isCfg) {
                            encBuf.position(info.offset)
                            encBuf.limit(info.offset + info.size)
                            muxer.writeSampleData(outTrack, encBuf, info)
                        }
                        if (info.flags and MediaCodec.BUFFER_FLAG_END_OF_STREAM != 0) encOutDone = true
                        encoder.releaseOutputBuffer(eOut, false)
                    }
                }
            }
            return muxerStarted
        } catch (e: Exception) {
            lastError = "${e.javaClass.simpleName}: ${e.message}"
            return false
        } finally {
            try { decoder?.stop() } catch (_: Exception) {}
            try { decoder?.release() } catch (_: Exception) {}
            try { encoder?.stop() } catch (_: Exception) {}
            try { encoder?.release() } catch (_: Exception) {}
            try { extractor?.release() } catch (_: Exception) {}
            try { muxer?.stop() } catch (_: Exception) {}
            try { muxer?.release() } catch (_: Exception) {}
        }
    }

    private fun findVideoTrack(extractor: MediaExtractor): Int {
        for (i in 0 until extractor.trackCount) {
            if (extractor.getTrackFormat(i).getString(MediaFormat.KEY_MIME)?.startsWith("video/") == true) return i
        }
        return -1
    }

    private fun copyVideoSamples(extractor: MediaExtractor, muxer: MediaMuxer, trackIndex: Int) {
        val buffer = ByteBuffer.allocate(1024 * 1024)
        val info = MediaCodec.BufferInfo()
        while (true) {
            buffer.clear()
            val size = extractor.readSampleData(buffer, 0)
            if (size < 0) break
            info.offset = 0
            info.size = size
            info.presentationTimeUs = extractor.sampleTime.coerceAtLeast(0L)
            info.flags = if (extractor.sampleFlags and MediaExtractor.SAMPLE_FLAG_SYNC != 0)
                MediaCodec.BUFFER_FLAG_KEY_FRAME else 0
            muxer.writeSampleData(trackIndex, buffer, info)
            extractor.advance()
        }
    }
}

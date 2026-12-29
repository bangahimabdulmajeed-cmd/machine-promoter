package com.machinepromoter

import android.content.Context
import android.net.Uri
import androidx.work.CoroutineWorker
import androidx.work.WorkerParameters
import androidx.work.workDataOf
import java.io.File
import java.util.UUID

/**
 * Fixed CoroutineWorker: no blocking CountDownLatch, UUID temp filenames,
 * and safe parallel execution with studio WAV voiceovers.
 */
class VideoWorker(ctx: Context, params: WorkerParameters) : CoroutineWorker(ctx, params) {
    override suspend fun doWork(): Result {
        val vp = inputData.getString("videoPath") ?: return Result.failure()
        val sc = inputData.getString("script") ?: return Result.failure()
        val cap = inputData.getString("caption") ?: ""
        val mn = inputData.getString("machineName") ?: "Product"
        val voice = inputData.getString("voice") ?: "Kore"

        val id = UUID.randomUUID().toString()
        val wav = File(applicationContext.filesDir, "vo_$id.wav")
        val out = File(applicationContext.filesDir, "out_$id.mp4")

        val vOk = VideoProcessor.makeVoiceoverWav(applicationContext, sc, voice, wav)
        if (!vOk) return Result.failure(workDataOf("error" to VideoProcessor.lastError))

        val videoUri = if (vp.startsWith("content://")) Uri.parse(vp) else Uri.fromFile(File(vp))
        val mOk = VideoProcessor.muxVoiceover(applicationContext, videoUri, wav, out)
        try { wav.delete() } catch (_: Exception) {}

        if (!mOk) return Result.failure(workDataOf("error" to VideoProcessor.lastError))

        GallerySaver.saveVideoToGallery(applicationContext, out)
        DraftStore.add(applicationContext, mn, cap, out)
        return Result.success(workDataOf("outputPath" to out.absolutePath))
    }
}

package com.machinepromoter

import android.content.Context
import android.graphics.Bitmap
import android.media.MediaMetadataRetriever
import android.net.Uri
import android.util.Base64
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import org.json.JSONArray
import org.json.JSONObject
import java.io.ByteArrayOutputStream
import java.io.File
import java.util.concurrent.TimeUnit

/**
 * Fixed & key-free CaptionEngine:
 * Routes all multimodal video frame inspection and Gemini 3.8 studio voiceovers
 * through your MachinePromoter server so zero secret keys ship inside the APK.
 */
object CaptionEngine {

    private val client = OkHttpClient.Builder()
        .connectTimeout(25, TimeUnit.SECONDS)
        .readTimeout(120, TimeUnit.SECONDS)
        .build()

    private val jsonType = "application/json; charset=utf-8".toMediaType()

    private fun footer(): String =
        "\nOrder now: https://wa.me/${BuildConfig.WHATSAPP_NUMBER} or ${BuildConfig.ALT_PHONE}"

    private fun fallbackCaption(name: String): String =
        "$name — reliable equipment ready for serious daily work.${footer()}"

    private fun fallbackScript(name: String): String =
        "Looking for a dependable $name? Built for daily business use, easy to operate, and ready for inspection before payment. Message us on WhatsApp today for pricing and fast delivery across Ghana."

    data class PromoKit(
        val detectedName: String,
        val caption: String,
        val voiceoverScript: String
    )

    fun extractKeyframes(context: Context, uri: Uri, maxFrames: Int = 4): Pair<Double, JSONArray> {
        val arr = JSONArray()
        var durationSec = 20.0
        val retriever = MediaMetadataRetriever()
        try {
            retriever.setDataSource(context, uri)
            val durMs = retriever.extractMetadata(MediaMetadataRetriever.METADATA_KEY_DURATION)?.toLongOrNull() ?: 20_000L
            durationSec = (durMs / 1000.0).coerceAtLeast(4.0)

            for (i in 0 until maxFrames) {
                val ratio = if (maxFrames == 1) 0.5 else 0.1 + (0.8 * i / (maxFrames - 1))
                val bmp = retriever.getFrameAtTime((durMs * ratio * 1000).toLong(), MediaMetadataRetriever.OPTION_CLOSEST_SYNC)
                if (bmp != null) {
                    val scale = minOf(1f, 640f / maxOf(bmp.width, bmp.height).toFloat())
                    val scaled = Bitmap.createScaledBitmap(bmp, (bmp.width * scale).toInt().coerceAtLeast(16), (bmp.height * scale).toInt().coerceAtLeast(16), true)
                    val out = ByteArrayOutputStream()
                    scaled.compress(Bitmap.CompressFormat.JPEG, 76, out)
                    val b64 = Base64.encodeToString(out.toByteArray(), Base64.NO_WRAP)
                    arr.put(JSONObject().apply {
                        put("timestampSec", durationSec * ratio)
                        put("mimeType", "image/jpeg")
                        put("dataUrl", "data:image/jpeg;base64,$b64")
                    })
                    if (scaled !== bmp) scaled.recycle()
                    bmp.recycle()
                }
            }
        } catch (_: Exception) {
            // Fall through safely with whatever frames were read
        } finally {
            try { retriever.release() } catch (_: Exception) {}
        }
        return durationSec to arr
    }

    fun generateFromVideo(
        context: Context,
        videoUri: Uri?,
        machineName: String,
        priceText: String = ""
    ): PromoKit {
        val safeName = machineName.ifBlank { "Featured Machine" }
        val (durationSec, frames) = if (videoUri != null) extractKeyframes(context, videoUri) else (20.0 to JSONArray())
        if (frames.length() == 0) {
            return PromoKit(safeName, fallbackCaption(safeName), fallbackScript(safeName))
        }

        return try {
            val brief = JSONObject().apply {
                put("productName", machineName)
                put("category", "Commercial Machine & Equipment")
                put("priceText", priceText)
                put("currency", "GHS")
                put("contactCta", "WhatsApp https://wa.me/${BuildConfig.WHATSAPP_NUMBER} or ${BuildConfig.ALT_PHONE}")
                put("targetAudience", "Small business owners and ready buyers in Ghana")
                put("location", "Ghana · Pickup & nationwide delivery")
                put("offerBonus", "Inspection before payment")
                put("tone", "direct_sales")
                put("language", "en-US")
                put("durationSec", durationSec)
                put("width", 1080)
                put("height", 1920)
                put("fileName", "$safeName.mp4")
            }

            val payload = JSONObject().apply {
                put("brief", brief)
                put("keyframes", frames)
            }.toString()

            val req = Request.Builder()
                .url("${BuildConfig.PROMOTER_API_BASE.trimEnd('/')}/api/analyze-video")
                .post(payload.toRequestBody(jsonType))
                .build()

            client.newCall(req).execute().use { resp ->
                if (!resp.isSuccessful) {
                    return PromoKit(safeName, fallbackCaption(safeName), fallbackScript(safeName))
                }
                val analysis = JSONObject(resp.body?.string().orEmpty()).getJSONObject("analysis")
                val detected = analysis.optString("detectedProduct", safeName).ifBlank { safeName }
                val vo = analysis.optString("fullVoiceoverScript", fallbackScript(detected))
                val platforms = analysis.optJSONArray("platforms")
                var caption = ""
                if (platforms != null) {
                    for (i in 0 until platforms.length()) {
                        val p = platforms.getJSONObject(i)
                        if (p.optString("platform") == "whatsapp") {
                            caption = p.optString("caption")
                            break
                        }
                    }
                    if (caption.isBlank() && platforms.length() > 0) {
                        caption = platforms.getJSONObject(0).optString("caption")
                    }
                }
                val finalCap = if (caption.isBlank()) fallbackCaption(detected) else "$caption${footer()}"
                PromoKit(detected, finalCap, vo)
            }
        } catch (_: Exception) {
            PromoKit(safeName, fallbackCaption(safeName), fallbackScript(safeName))
        }
    }

    fun generateAll(machineName: String): Pair<String, String> =
        fallbackCaption(machineName) to fallbackScript(machineName)

    fun generateCaption(machineName: String): String =
        fallbackCaption(machineName)

    /**
     * Downloads a natural 24kHz WAV voiceover synthesized by your backend.
     * Returns true on success so VideoProcessor can mux it directly into the MP4.
     */
    fun downloadVoiceoverWav(script: String, voice: String, outFile: File): Boolean {
        return try {
            val payload = JSONObject().apply {
                put("mode", "single")
                put("voice", voice.ifBlank { "Kore" })
                put("language", "en-US")
                put("styleDirection", "Warm, confident showroom host speaking directly to buyers in Ghana")
                put("script", script)
            }.toString()

            val req = Request.Builder()
                .url("${BuildConfig.PROMOTER_API_BASE.trimEnd('/')}/api/voiceover")
                .post(payload.toRequestBody(jsonType))
                .build()

            client.newCall(req).execute().use { resp ->
                if (!resp.isSuccessful) return false
                val audioPath = JSONObject(resp.body?.string().orEmpty())
                    .getJSONObject("voiceover")
                    .getString("audioUrl")
                val url = if (audioPath.startsWith("http")) audioPath
                    else "${BuildConfig.PROMOTER_API_BASE.trimEnd('/')}$audioPath"

                val getReq = Request.Builder().url(url).get().build()
                client.newCall(getReq).execute().use { audioResp ->
                    if (!audioResp.isSuccessful) return false
                    val bytes = audioResp.body?.bytes() ?: return false
                    outFile.parentFile?.mkdirs()
                    outFile.writeBytes(bytes)
                    outFile.exists() && outFile.length() > 1000
                }
            }
        } catch (_: Exception) {
            false
        }
    }
}

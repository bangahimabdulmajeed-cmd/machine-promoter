package com.machinepromoter

import android.content.Context
import android.content.Intent
import android.net.Uri

object ShareHelper {
    fun shareVideoWithCaption(
        context: Context,
        videoUri: Uri,
        caption: String,
        vararg targetPackages: String
    ) {
        val base = Intent(Intent.ACTION_SEND).apply {
            type = "video/mp4"
            putExtra(Intent.EXTRA_STREAM, videoUri)
            putExtra(Intent.EXTRA_TEXT, caption)
            addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
        }
        for (pkg in targetPackages) {
            val intent = Intent(base).setPackage(pkg)
            if (intent.resolveActivity(context.packageManager) != null) {
                context.startActivity(intent)
                return
            }
        }
        context.startActivity(Intent.createChooser(base, "Share to..."))
    }
}

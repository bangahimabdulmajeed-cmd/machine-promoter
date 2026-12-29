package com.machinepromoter

import android.net.Uri
import android.os.Bundle
import android.provider.OpenableColumns
import android.view.LayoutInflater
import android.view.ViewGroup
import android.widget.EditText
import android.widget.LinearLayout
import android.widget.Toast
import androidx.activity.result.contract.ActivityResultContracts
import androidx.appcompat.app.AlertDialog
import androidx.appcompat.app.AppCompatActivity
import androidx.lifecycle.lifecycleScope
import androidx.recyclerview.widget.LinearLayoutManager
import androidx.recyclerview.widget.RecyclerView
import androidx.work.*
import com.machinepromoter.databinding.ActivityBatchBinding
import com.machinepromoter.databinding.ItemBatchRowBinding
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import java.io.File
import java.util.UUID
import java.util.concurrent.TimeUnit

/**
 * Fixed BatchActivity:
 * - Reads real video display names (never "batch_1798314804_0").
 * - Generates BOTH caption AND voiceover script from video frames.
 * - Lets you edit name & script before queuing WorkManager jobs.
 */
class BatchActivity : AppCompatActivity() {
    private lateinit var b: ActivityBatchBinding
    private val items = mutableListOf<Item>()

    private val pick = registerForActivityResult(ActivityResultContracts.GetMultipleContents()) { uris ->
        if (uris.isNullOrEmpty()) return@registerForActivityResult
        lifecycleScope.launch {
            val added = withContext(Dispatchers.IO) {
                uris.mapIndexed { idx, uri ->
                    val label = queryDisplayName(uri) ?: "Machine ${items.size + idx + 1}"
                    val dest = File(filesDir, "batch_${UUID.randomUUID()}.mp4")
                    contentResolver.openInputStream(uri)?.use { i -> dest.outputStream().use { i.copyTo(it) } }
                    Item(name = label, script = "", videoPath = dest.absolutePath, caption = "")
                }
            }
            items.addAll(added)
            b.tvBatchStatus.text = "${items.size} video(s) queued"
            refresh()
        }
    }

    override fun onCreate(s: Bundle?) {
        super.onCreate(s)
        b = ActivityBatchBinding.inflate(layoutInflater)
        setContentView(b.root)
        b.rvBatch.layoutManager = LinearLayoutManager(this)

        b.btnAddVideos.setOnClickListener { pick.launch("video/*") }

        b.btnGenerateAll.setOnClickListener {
            if (items.isEmpty()) { Toast.makeText(this, "Add videos first", Toast.LENGTH_SHORT).show(); return@setOnClickListener }
            b.tvBatchStatus.text = "Inspecting videos & generating captions + scripts..."
            lifecycleScope.launch {
                val updated = withContext(Dispatchers.IO) {
                    items.map { item ->
                        if (item.caption.isBlank() || item.script.isBlank()) {
                            val kit = CaptionEngine.generateFromVideo(this@BatchActivity, Uri.fromFile(File(item.videoPath)), item.name)
                            item.copy(
                                name = kit.detectedName.ifBlank { item.name },
                                caption = kit.caption,
                                script = kit.voiceoverScript
                            )
                        } else item
                    }
                }
                items.clear()
                items.addAll(updated)
                b.tvBatchStatus.text = "All kits ready — review or tap Process All"
                refresh()
            }
        }

        b.btnProcessAll.setOnClickListener {
            val ready = items.filter { it.script.isNotBlank() && it.videoPath.isNotBlank() }
            if (ready.isEmpty()) {
                Toast.makeText(this, "Tap Generate Kits or edit scripts first", Toast.LENGTH_SHORT).show()
                return@setOnClickListener
            }
            val wm = WorkManager.getInstance(this)
            ready.forEach {
                val req = OneTimeWorkRequestBuilder<VideoWorker>()
                    .setInputData(workDataOf(
                        "videoPath" to it.videoPath,
                        "script" to it.script,
                        "caption" to it.caption,
                        "machineName" to it.name,
                        "voice" to "Kore"
                    ))
                    .setConstraints(Constraints.Builder().setRequiredNetworkType(NetworkType.CONNECTED).build())
                    .setBackoffCriteria(BackoffPolicy.LINEAR, 30, TimeUnit.SECONDS)
                    .addTag("batch")
                    .build()
                wm.enqueue(req)
            }
            Toast.makeText(this, "Queued ${ready.size} video(s) for voiceover & export", Toast.LENGTH_SHORT).show()
            b.tvBatchStatus.text = "Processing ${ready.size} video(s) in background..."
        }

        b.btnBack.setOnClickListener { finish() }
    }

    private fun queryDisplayName(uri: Uri): String? {
        return try {
            contentResolver.query(uri, arrayOf(OpenableColumns.DISPLAY_NAME), null, null, null)?.use { c ->
                if (c.moveToFirst()) c.getString(0)?.substringBeforeLast('.')?.replace('_', ' ')?.replace('-', ' ')?.trim() else null
            }
        } catch (_: Exception) { null }
    }

    private fun refresh() {
        b.rvBatch.adapter = Adapter(items) { showEdit(it) }
    }

    private fun showEdit(pos: Int) {
        val current = items[pos]
        val box = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(48, 24, 48, 12)
        }
        val nameEdit = EditText(this).apply { setText(current.name); hint = "Machine name" }
        val scriptEdit = EditText(this).apply { setText(current.script); hint = "Voiceover script"; minLines = 4 }
        box.addView(nameEdit)
        box.addView(scriptEdit)

        AlertDialog.Builder(this)
            .setTitle("Edit Batch Item")
            .setView(box)
            .setPositiveButton("Save") { _, _ ->
                items[pos] = current.copy(
                    name = nameEdit.text.toString().trim().ifBlank { current.name },
                    script = scriptEdit.text.toString().trim()
                )
                refresh()
            }
            .setNegativeButton("Cancel", null)
            .show()
    }

    data class Item(val name: String, val script: String, val videoPath: String, val caption: String)

    inner class Adapter(private val list: List<Item>, private val onEdit: (Int) -> Unit) :
        RecyclerView.Adapter<Adapter.VH>() {
        inner class VH(val vb: ItemBatchRowBinding) : RecyclerView.ViewHolder(vb.root)
        override fun onCreateViewHolder(p: ViewGroup, t: Int) =
            VH(ItemBatchRowBinding.inflate(LayoutInflater.from(p.context), p, false))
        override fun onBindViewHolder(h: VH, pos: Int) {
            val item = list[pos]
            h.vb.tvName.text = item.name
            h.vb.tvCaption.text = item.caption.ifBlank { "No caption yet" }
            h.vb.tvScript.text = item.script.ifBlank { "No script yet — tap Generate Kits" }
            h.vb.btnEditScript.setOnClickListener { onEdit(pos) }
        }
        override fun getItemCount() = list.size
    }
}

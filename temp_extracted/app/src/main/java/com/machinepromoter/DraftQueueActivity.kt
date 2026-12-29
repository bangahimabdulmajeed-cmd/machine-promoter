package com.machinepromoter

import android.content.Intent
import android.os.Bundle
import android.view.LayoutInflater
import android.view.View
import android.view.ViewGroup
import android.widget.Toast
import androidx.appcompat.app.AppCompatActivity
import androidx.core.content.FileProvider
import androidx.lifecycle.lifecycleScope
import androidx.recyclerview.widget.DiffUtil
import androidx.recyclerview.widget.LinearLayoutManager
import androidx.recyclerview.widget.ListAdapter
import androidx.recyclerview.widget.RecyclerView
import com.machinepromoter.databinding.ActivityDraftQueueBinding
import com.machinepromoter.databinding.ItemDraftBinding
import kotlinx.coroutines.flow.collectLatest
import kotlinx.coroutines.launch
import java.io.File

class DraftQueueActivity : AppCompatActivity() {
    private lateinit var b: ActivityDraftQueueBinding
    private lateinit var adapter: DraftAdapter

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        b = ActivityDraftQueueBinding.inflate(layoutInflater)
        setContentView(b.root)

        adapter = DraftAdapter()
        b.rvDrafts.layoutManager = LinearLayoutManager(this)
        b.rvDrafts.adapter = adapter

        b.btnClearShared.setOnClickListener {
            lifecycleScope.launch {
                DraftStore.clearShared(this@DraftQueueActivity)
                toast("Cleared shared drafts")
            }
        }

        lifecycleScope.launch {
            MachineDb.get(this@DraftQueueActivity).drafts().observeAll().collectLatest { list ->
                b.tvEmpty.visibility = if (list.isEmpty()) View.VISIBLE else View.GONE
                adapter.submitList(list)
            }
        }
    }

    private fun shareDraft(d: Draft, vararg packages: String) {
        val f = File(d.videoPath)
        if (!f.exists()) {
            toast("Video file was moved or deleted")
            return
        }
        val uri = FileProvider.getUriForFile(this, "$packageName.fileprovider", f)
        if (packages.isNotEmpty()) {
            ShareHelper.shareVideoWithCaption(this, uri, d.caption, *packages)
        } else {
            val base = Intent(Intent.ACTION_SEND).apply {
                type = "video/mp4"
                putExtra(Intent.EXTRA_STREAM, uri)
                putExtra(Intent.EXTRA_TEXT, d.caption)
                addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
            }
            startActivity(Intent.createChooser(base, "Share to..."))
        }
        lifecycleScope.launch { DraftStore.markShared(this@DraftQueueActivity, d) }
    }

    private fun toast(s: String) = Toast.makeText(this, s, Toast.LENGTH_SHORT).show()

    inner class DraftAdapter : ListAdapter<Draft, DraftAdapter.VH>(object : DiffUtil.ItemCallback<Draft>() {
        override fun areItemsTheSame(a: Draft, b: Draft) = a.id == b.id
        override fun areContentsTheSame(a: Draft, b: Draft) = a == b
    }) {
        inner class VH(val vb: ItemDraftBinding) : RecyclerView.ViewHolder(vb.root)
        override fun onCreateViewHolder(p: ViewGroup, t: Int) =
            VH(ItemDraftBinding.inflate(LayoutInflater.from(p.context), p, false))
        override fun onBindViewHolder(h: VH, pos: Int) {
            val d = getItem(pos)
            h.vb.tvDraftName.text = d.machineName
            h.vb.tvDraftCaption.text = d.caption
            h.vb.tvDraftMeta.text = if (d.shared) "Shared" else "Ready to post"
            h.vb.btnShareWa.setOnClickListener { shareDraft(d, "com.whatsapp.w4b", "com.whatsapp") }
            h.vb.btnShareTt.setOnClickListener { shareDraft(d, "com.zhiliaoapp.musically", "com.ss.android.ugc.trill") }
            h.vb.btnShare.setOnClickListener { shareDraft(d) }
            h.vb.btnDelete.setOnClickListener { lifecycleScope.launch { DraftStore.remove(this@DraftQueueActivity, d) } }
        }
    }
}

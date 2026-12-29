package com.machinepromoter

import android.Manifest
import android.content.Intent
import android.content.pm.PackageManager
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.view.View
import android.view.ViewGroup
import android.widget.ArrayAdapter
import android.widget.Toast
import androidx.activity.result.contract.ActivityResultContracts
import androidx.appcompat.app.AppCompatActivity
import androidx.core.content.ContextCompat
import androidx.core.content.FileProvider
import androidx.lifecycle.lifecycleScope
import androidx.recyclerview.widget.DiffUtil
import androidx.recyclerview.widget.LinearLayoutManager
import androidx.recyclerview.widget.ListAdapter
import androidx.recyclerview.widget.RecyclerView
import com.machinepromoter.databinding.ActivityMainBinding
import com.machinepromoter.databinding.ItemMachineBinding
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.flow.collectLatest
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import java.io.File
import java.util.UUID

class MainActivity : AppCompatActivity() {
    private lateinit var b: ActivityMainBinding
    private lateinit var machineAdapter: MachineAdapter
    private var selectedVideoUri: Uri? = null
    private var processedVideo: File? = null
    private var caption: String = ""
    private var currentMachine: Machine? = null
    private val voices = listOf("Kore", "Puck", "Charon", "Fenrir", "Zephyr")

    private val pickVideo = registerForActivityResult(ActivityResultContracts.GetContent()) { uri ->
        if (uri != null) {
            selectedVideoUri = uri
            processedVideo = null
            b.tvVideoPath.text = "Selected: ${uri.lastPathSegment ?: uri}"
            b.vvPreview.visibility = View.VISIBLE
            b.vvPreview.setVideoURI(uri)
            b.vvPreview.setOnPreparedListener { mp ->
                mp.isLooping = true
                b.vvPreview.start()
            }
        }
    }

    private val reqPerms = registerForActivityResult(ActivityResultContracts.RequestMultiplePermissions()) {}

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        b = ActivityMainBinding.inflate(layoutInflater)
        setContentView(b.root)

        val perms = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
            arrayOf(
                Manifest.permission.POST_NOTIFICATIONS,
                Manifest.permission.READ_MEDIA_VIDEO,
                Manifest.permission.READ_MEDIA_AUDIO
            )
        } else {
            arrayOf(Manifest.permission.READ_EXTERNAL_STORAGE)
        }
        val missing = perms.filter { ContextCompat.checkSelfPermission(this, it) != PackageManager.PERMISSION_GRANTED }
        if (missing.isNotEmpty()) reqPerms.launch(missing.toTypedArray())

        b.spVoice.adapter = ArrayAdapter(this, android.R.layout.simple_spinner_dropdown_item, voices)

        machineAdapter = MachineAdapter(::loadMachine, ::deleteMachine)
        b.rvMachines.layoutManager = LinearLayoutManager(this)
        b.rvMachines.adapter = machineAdapter

        lifecycleScope.launch {
            MachineDb.get(this@MainActivity).dao().observeAll().collectLatest { list ->
                machineAdapter.submitList(list)
            }
        }

        b.btnDraftQueue.setOnClickListener { startActivity(Intent(this, DraftQueueActivity::class.java)) }
        b.btnBatch.setOnClickListener { startActivity(Intent(this, BatchActivity::class.java)) }
        b.btnPickVideo.setOnClickListener { pickVideo.launch("video/*") }

        b.btnGenerate.setOnClickListener {
            val name = b.etMachineName.text.toString().trim()
            val price = b.etPrice.text.toString().trim()
            if (name.isEmpty() && selectedVideoUri == null) {
                toast("Pick a video or enter a machine name")
                return@setOnClickListener
            }
            b.tvStatus.text = "Inspecting video & building promo kit..."
            lifecycleScope.launch {
                val kit = withContext(Dispatchers.IO) {
                    CaptionEngine.generateFromVideo(this@MainActivity, selectedVideoUri, name, price)
                }
                caption = kit.caption
                b.etMachineName.setText(kit.detectedName)
                b.tvCaption.text = kit.caption
                b.etVoiceScript.setText(kit.voiceoverScript)

                val m = Machine(
                    id = currentMachine?.id ?: 0,
                    name = kit.detectedName,
                    priceText = price,
                    script = kit.voiceoverScript,
                    caption = kit.caption
                )
                val id = withContext(Dispatchers.IO) { MachineDb.get(this@MainActivity).dao().insert(m) }
                currentMachine = m.copy(id = id)
                b.tvStatus.text = "Promo kit saved"
            }
        }

        b.btnProcessVideo.setOnClickListener {
            val vUri = selectedVideoUri ?: run { toast("Pick video first"); return@setOnClickListener }
            val script = b.etVoiceScript.text.toString().trim()
            if (script.isEmpty()) { toast("Generate or enter script first"); return@setOnClickListener }
            val voice = voices[b.spVoice.selectedItemPosition]
            val id = UUID.randomUUID().toString()
            val wav = File(filesDir, "vo_$id.wav")
            val out = File(filesDir, "out_$id.mp4")

            lifecycleScope.launch {
                b.tvStatus.text = "Generating $voice studio voiceover..."
                val vOk = VideoProcessor.makeVoiceoverWav(this@MainActivity, script, voice, wav)
                if (!vOk) {
                    b.tvStatus.text = "Voiceover failed: ${VideoProcessor.lastError}"
                    toast("Voiceover failed")
                    return@launch
                }

                b.tvStatus.text = "Adding voiceover to video..."
                val mOk = VideoProcessor.muxVoiceover(this@MainActivity, vUri, wav, out)
                try { wav.delete() } catch (_: Exception) {}

                if (mOk) {
                    processedVideo = out
                    GallerySaver.saveVideoToGallery(this@MainActivity, out)
                    DraftStore.add(
                        this@MainActivity,
                        b.etMachineName.text.toString().ifBlank { "Product" },
                        caption,
                        out
                    )
                    b.vvPreview.setVideoURI(Uri.fromFile(out))
                    b.vvPreview.start()
                    b.tvStatus.text = "Ready — saved to Gallery & Draft Queue"
                } else {
                    b.tvStatus.text = "Mux failed: ${VideoProcessor.lastError}"
                }
            }
        }

        b.btnShareWhatsApp.setOnClickListener { shareTo("com.whatsapp.w4b", "com.whatsapp") }
        b.btnShareTikTok.setOnClickListener { shareTo("com.zhiliaoapp.musically", "com.ss.android.ugc.trill") }
        b.btnShareFacebook.setOnClickListener { shareTo("com.facebook.katana", "com.facebook.lite") }
    }

    private fun loadMachine(m: Machine) {
        currentMachine = m
        b.etMachineName.setText(m.name)
        b.etPrice.setText(m.priceText)
        b.etVoiceScript.setText(m.script)
        caption = m.caption
        b.tvCaption.text = m.caption
    }

    private fun deleteMachine(m: Machine) {
        lifecycleScope.launch { withContext(Dispatchers.IO) { MachineDb.get(this@MainActivity).dao().delete(m) } }
    }

    private fun shareTo(vararg packages: String) {
        val f = processedVideo ?: run { toast("Add voiceover to video first"); return }
        val uri = FileProvider.getUriForFile(this, "$packageName.fileprovider", f)
        ShareHelper.shareVideoWithCaption(this, uri, caption, *packages)
    }

    private fun toast(s: String) = Toast.makeText(this, s, Toast.LENGTH_SHORT).show()

    inner class MachineAdapter(
        private val onLoad: (Machine) -> Unit,
        private val onDelete: (Machine) -> Unit
    ) : ListAdapter<Machine, MachineAdapter.VH>(object : DiffUtil.ItemCallback<Machine>() {
        override fun areItemsTheSame(a: Machine, b: Machine) = a.id == b.id
        override fun areContentsTheSame(a: Machine, b: Machine) = a == b
    }) {
        inner class VH(val vb: ItemMachineBinding) : RecyclerView.ViewHolder(vb.root)
        override fun onCreateViewHolder(p: ViewGroup, t: Int) = VH(ItemMachineBinding.inflate(layoutInflater, p, false))
        override fun onBindViewHolder(h: VH, pos: Int) {
            val m = getItem(pos)
            h.vb.tvMachineName.text = if (m.priceText.isBlank()) m.name else "${m.name} (GHS ${m.priceText})"
            h.vb.tvMachineCaption.text = m.caption
            h.vb.btnLoadMachine.setOnClickListener { onLoad(m) }
            h.vb.btnDeleteMachine.setOnClickListener { onDelete(m) }
        }
    }
}

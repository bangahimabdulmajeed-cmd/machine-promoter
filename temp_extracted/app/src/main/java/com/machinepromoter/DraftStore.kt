package com.machinepromoter

import android.content.Context
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import java.io.File

object DraftStore {
    suspend fun add(c: Context, name: String, cap: String, f: File): Long =
        withContext(Dispatchers.IO) {
            MachineDb.get(c).drafts().insert(
                Draft(machineName = name, caption = cap, videoPath = f.absolutePath)
            )
        }

    suspend fun markShared(c: Context, d: Draft) =
        withContext(Dispatchers.IO) {
            MachineDb.get(c).drafts().update(d.copy(shared = true))
        }

    suspend fun remove(c: Context, d: Draft) =
        withContext(Dispatchers.IO) {
            try { File(d.videoPath).delete() } catch (_: Exception) {}
            MachineDb.get(c).drafts().delete(d)
        }

    suspend fun clearShared(c: Context) =
        withContext(Dispatchers.IO) {
            MachineDb.get(c).drafts().clearShared()
        }
}

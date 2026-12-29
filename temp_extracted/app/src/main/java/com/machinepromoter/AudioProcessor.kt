package com.machinepromoter

import java.io.File
import java.io.RandomAccessFile

object AudioProcessor {

    data class WavInfo(
        val sampleRate: Int,
        val channels: Int,
        val bitsPerSample: Int,
        val dataOffset: Long,
        val dataSize: Long
    )

    private fun readIntLE(bytes: ByteArray, offset: Int = 0): Int =
        (bytes[offset].toInt() and 0xff) or
            ((bytes[offset + 1].toInt() and 0xff) shl 8) or
            ((bytes[offset + 2].toInt() and 0xff) shl 16) or
            ((bytes[offset + 3].toInt() and 0xff) shl 24)

    private fun readShortLE(bytes: ByteArray, offset: Int = 0): Int =
        (bytes[offset].toInt() and 0xff) or
            ((bytes[offset + 1].toInt() and 0xff) shl 8)

    fun readWavInfo(file: File): WavInfo? {
        return try {
            RandomAccessFile(file, "r").use { raf ->
                if (raf.length() < 12) return null
                val header = ByteArray(12)
                raf.readFully(header)
                if (String(header, 0, 4, Charsets.US_ASCII) != "RIFF" ||
                    String(header, 8, 4, Charsets.US_ASCII) != "WAVE"
                ) return null

                var sampleRate = 0
                var channels = 0
                var bitsPerSample = 0
                var audioFormat = 0
                var dataOffset = -1L
                var dataSize = 0L

                while (raf.filePointer + 8 <= raf.length()) {
                    val chunkIdBytes = ByteArray(4)
                    raf.readFully(chunkIdBytes)
                    val chunkSizeBytes = ByteArray(4)
                    raf.readFully(chunkSizeBytes)

                    val chunkId = String(chunkIdBytes, Charsets.US_ASCII)
                    val chunkSize = readIntLE(chunkSizeBytes).toLong() and 0xffffffffL
                    val chunkDataStart = raf.filePointer

                    when (chunkId) {
                        "fmt " -> {
                            if (chunkSize < 16L || chunkSize > Int.MAX_VALUE) return null
                            val fmt = ByteArray(chunkSize.toInt())
                            raf.readFully(fmt)
                            audioFormat = readShortLE(fmt, 0)
                            channels = readShortLE(fmt, 2)
                            sampleRate = readIntLE(fmt, 4)
                            bitsPerSample = readShortLE(fmt, 14)
                            if (audioFormat != 1) return null
                        }
                        "data" -> {
                            dataOffset = chunkDataStart
                            dataSize = minOf(chunkSize, raf.length() - chunkDataStart)
                            raf.seek(chunkDataStart + dataSize)
                        }
                        else -> raf.seek(minOf(raf.length(), chunkDataStart + chunkSize))
                    }

                    if ((chunkSize and 1L) != 0L && raf.filePointer < raf.length()) {
                        raf.seek(raf.filePointer + 1)
                    }

                    if (audioFormat == 1 && sampleRate > 0 && channels > 0 &&
                        bitsPerSample > 0 && dataOffset >= 0 && dataSize > 0
                    ) {
                        return WavInfo(sampleRate, channels, bitsPerSample, dataOffset, dataSize)
                    }
                }
                null
            }
        } catch (_: Exception) {
            null
        }
    }

    fun extractPcm(file: File): ByteArray? {
        val info = readWavInfo(file) ?: return null
        if (info.dataSize <= 0 || info.dataSize > Int.MAX_VALUE) return null
        return try {
            RandomAccessFile(file, "r").use { raf ->
                raf.seek(info.dataOffset)
                val pcm = ByteArray(info.dataSize.toInt())
                raf.readFully(pcm)
                pcm
            }
        } catch (_: Exception) {
            null
        }
    }
}

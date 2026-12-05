// Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE.
package com.tempura446.zpdf

import android.content.Context
import android.net.Uri
import androidx.core.content.FileProvider
import org.json.JSONObject
import java.io.DataOutputStream
import java.io.File
import java.io.FileOutputStream
import java.net.DatagramPacket
import java.net.DatagramSocket
import java.net.HttpURLConnection
import java.net.InetAddress
import java.net.URL
import java.util.UUID

data class DiscoveredDesktop(
    val name: String,
    val ip: String,
    val port: Int,
    val version: String,
) {
    val baseUrl: String get() = "http://$ip:$port/"
}

data class DesktopOpenFile(
    val id: String,
    val name: String,
    val sizeBytes: Long,
    val source: String = "open", // "open" | "library"
    val folder: String = "Open Tab",
)

/**
 * ZPDF Desktop <-> Android Instant LAN Companion Engine ("AirDrop for PDFs").
 *
 * - Zero-typing UDP LAN Auto-Discovery (finds ZPDF Desktop on Wi-Fi in <600ms)
 * - Pull live open Desktop tabs AND Desktop Bookshelf library books onto Android for 100% offline reading
 * - Auto-Beam freshly scanned PDFs straight into a live ZPDF Desktop tab in <1s
 * - Two-way reading progress, favorites & bookmarks sync over local Wi-Fi
 */
object CompanionSync {
    private const val DISCOVERY_PORT = 48765
    private const val PROBE_MAGIC = "ZPDF_DISCOVER_V1"
    private const val KEY_AUTO_BEAM_SCANS = "auto_beam_scans"

    fun isAutoBeamScansEnabled(context: Context): Boolean =
        context.applicationContext
            .getSharedPreferences(MainActivity.COMPANION_PREFS_NAME, Context.MODE_PRIVATE)
            .getBoolean(KEY_AUTO_BEAM_SCANS, false)

    fun setAutoBeamScansEnabled(context: Context, enabled: Boolean) {
        context.applicationContext
            .getSharedPreferences(MainActivity.COMPANION_PREFS_NAME, Context.MODE_PRIVATE)
            .edit()
            .putBoolean(KEY_AUTO_BEAM_SCANS, enabled)
            .apply()
    }

    fun parseBaseAndToken(rawUrl: String): Pair<String, String> {
        val trimmed = rawUrl.trim()
        val hashIdx = trimmed.indexOf('#')
        val basePart = (if (hashIdx >= 0) trimmed.substring(0, hashIdx) else trimmed).trimEnd('/')
        var token = ""
        if (hashIdx >= 0) {
            val frag = trimmed.substring(hashIdx + 1)
            for (part in frag.split("&")) {
                if (part.startsWith("token=")) {
                    token = part.removePrefix("token=").trim()
                    break
                }
            }
        }
        return Pair(basePart, token)
    }

    /**
     * Broadcast UDP discovery probe on local Wi-Fi and collect all responding ZPDF Desktop PCs.
     */
    fun discoverDesktops(timeoutMs: Int = 750): List<DiscoveredDesktop> {
        val found = LinkedHashMap<String, DiscoveredDesktop>()
        var sock: DatagramSocket? = null
        try {
            sock = DatagramSocket().apply {
                broadcast = true
                soTimeout = 250
            }
            val probe = PROBE_MAGIC.toByteArray(Charsets.UTF_8)
            val pkt = DatagramPacket(probe, probe.size, InetAddress.getByName("255.255.255.255"), DISCOVERY_PORT)
            sock.send(pkt)

            val deadline = System.currentTimeMillis() + timeoutMs
            val buf = ByteArray(1024)
            while (System.currentTimeMillis() < deadline) {
                try {
                    val resp = DatagramPacket(buf, buf.size)
                    sock.receive(resp)
                    val text = String(resp.data, 0, resp.length, Charsets.UTF_8)
                    val j = JSONObject(text)
                    if (j.optString("service") != "zpdf") continue
                    val ip = resp.address?.hostAddress?.trim().orEmpty()
                    val port = j.optInt("port", 0)
                    if (ip.isBlank() || !PairedComputersStore.isPrivateLanHost(ip) || port !in 1..65535) continue
                    val key = "$ip:$port"
                    found[key] = DiscoveredDesktop(
                        name = j.optString("name", "ZPDF Desktop"),
                        ip = ip,
                        port = port,
                        version = j.optString("version", ""),
                    )
                } catch (_: Exception) {
                    // Timeout slice; continue until deadline
                }
            }
        } catch (_: Exception) {
            // Network/broadcast unavailable
        } finally {
            try { sock?.close() } catch (_: Exception) {}
        }
        return found.values.toList()
    }

    /**
     * Fetch open tabs AND Desktop Bookshelf library books from the paired ZPDF Desktop PC.
     * Falls back seamlessly to `/api/companion/files` on older Desktop versions.
     */
    fun fetchDesktopFiles(serverUrl: String): List<DesktopOpenFile> {
        val (base, token) = parseBaseAndToken(serverUrl)
        fun requestList(endpoint: String): List<DesktopOpenFile>? {
            val conn = (URL("$base$endpoint").openConnection() as HttpURLConnection).apply {
                connectTimeout = 3500
                readTimeout = 4500
                requestMethod = "GET"
                if (token.isNotEmpty()) setRequestProperty("X-Pdfm-Token", token)
            }
            try {
                if (conn.responseCode == 404) return null
                if (conn.responseCode !in 200..299) {
                    throw IllegalStateException("Desktop returned HTTP ${conn.responseCode} (check LAN token)")
                }
                val body = conn.inputStream.bufferedReader(Charsets.UTF_8).use { it.readText() }
                val arr = JSONObject(body).optJSONArray("files") ?: return emptyList()
                val out = ArrayList<DesktopOpenFile>()
                for (i in 0 until arr.length()) {
                    val o = arr.optJSONObject(i) ?: continue
                    val id = o.optString("id", "")
                    val name = o.optString("name", "document.pdf")
                    if (id.isNotBlank()) {
                        out.add(
                            DesktopOpenFile(
                                id = id,
                                name = name,
                                sizeBytes = o.optLong("size_bytes", 0L),
                                source = o.optString("source", "open"),
                                folder = o.optString("folder", "Open Tab"),
                            )
                        )
                    }
                }
                return out
            } finally {
                conn.disconnect()
            }
        }
        return requestList("/api/companion/library") ?: requestList("/api/companion/files") ?: emptyList()
    }

    /**
     * Download an open tab OR Desktop Bookshelf library book into local storage for 100% offline reading.
     */
    fun pullDesktopFile(context: Context, serverUrl: String, file: DesktopOpenFile): Uri {
        val (base, token) = parseBaseAndToken(serverUrl)
        val endpoint = if (file.source == "library") {
            "$base/api/companion/library/download?id=${android.net.Uri.encode(file.id)}"
        } else {
            "$base/api/file/${android.net.Uri.encode(file.id)}"
        }
        val conn = (URL(endpoint).openConnection() as HttpURLConnection).apply {
            connectTimeout = 4000
            readTimeout = 20000
            requestMethod = "GET"
            if (token.isNotEmpty()) setRequestProperty("X-Pdfm-Token", token)
        }
        try {
            if (conn.responseCode !in 200..299) {
                throw IllegalStateException("Download failed (HTTP ${conn.responseCode})")
            }
            val syncDir = File(context.applicationContext.filesDir, "desktop_sync").apply { mkdirs() }
            val safeName = file.name.replace(Regex("[^A-Za-z0-9._-]+"), "_")
                .trimStart('.')
                .ifBlank { "desktop_doc.pdf" }
            val outFile = File(syncDir, safeName)
            require(outFile.canonicalFile.parentFile == syncDir.canonicalFile) {
                "Invalid synced filename"
            }
            val partFile = File(syncDir, "$safeName.part")
            try {
                conn.inputStream.use { input ->
                    FileOutputStream(partFile).use { output ->
                        input.copyTo(output, bufferSize = 65536)
                    }
                }
                if (outFile.exists()) outFile.delete()
                if (!partFile.renameTo(outFile)) {
                    partFile.copyTo(outFile, overwrite = true)
                    partFile.delete()
                }
            } catch (e: Exception) {
                try { partFile.delete() } catch (_: Exception) {}
                throw e
            }
            return FileProvider.getUriForFile(context, "${context.packageName}.fileprovider", outFile)
        } finally {
            conn.disconnect()
        }
    }

    /**
     * Beam a local Android file (PDF, scan, annotated doc, CBZ, etc.) straight to ZPDF Desktop,
     * where it opens automatically in a new Desktop tab. Streams in 64 KB chunks to prevent OOM.
     */
    fun sendFileToDesktop(context: Context, serverUrl: String, uri: Uri): String {
        val (base, token) = parseBaseAndToken(serverUrl)
        val name = DocumentOpener.queryDisplayName(context, uri)
        val safeFilename = name.replace(Regex("[\r\n\"\\\\]"), "_").ifBlank { "document.pdf" }

        val boundary = "----ZpdfBoundary${UUID.randomUUID().toString().replace("-", "")}"
        val headerBytes = buildString {
            append("--$boundary\r\n")
            append("Content-Disposition: form-data; name=\"mode\"\r\n\r\nopen\r\n")
            append("--$boundary\r\n")
            append("Content-Disposition: form-data; name=\"file\"; filename=\"$safeFilename\"\r\n")
            append("Content-Type: application/octet-stream\r\n\r\n")
        }.toByteArray(Charsets.UTF_8)
        val footerBytes = "\r\n--$boundary--\r\n".toByteArray(Charsets.UTF_8)

        val conn = (URL("$base/api/companion/drop").openConnection() as HttpURLConnection).apply {
            connectTimeout = 4000
            readTimeout = 30000
            requestMethod = "POST"
            doOutput = true
            setChunkedStreamingMode(65536)
            setRequestProperty("Content-Type", "multipart/form-data; boundary=$boundary")
            if (token.isNotEmpty()) setRequestProperty("X-Pdfm-Token", token)
        }
        try {
            val input = context.contentResolver.openInputStream(uri)
                ?: throw IllegalStateException("Cannot read local file")
            input.use { src ->
                conn.outputStream.use { out ->
                    out.write(headerBytes)
                    src.copyTo(out, bufferSize = 65536)
                    out.write(footerBytes)
                    out.flush()
                }
            }
            if (conn.responseCode !in 200..299) {
                throw IllegalStateException("Desktop rejected file (HTTP ${conn.responseCode})")
            }
            return name
        } finally {
            conn.disconnect()
        }
    }

    /**
     * Two-way reading position, favorites & bookmarks sync between Android and ZPDF Desktop.
     * Returns the number of local documents updated from Desktop.
     */
    fun syncReadingProgress(context: Context, serverUrl: String): Int {
        val (base, token) = parseBaseAndToken(serverUrl)
        val localDocs = RecentDocsStore.list(context)
        val bmPrefs = context.getSharedPreferences("zpdf_offline_bookmarks", Context.MODE_PRIVATE)
        val itemsArr = org.json.JSONArray()
        for (doc in localDocs) {
            val bmRaw = bmPrefs.getStringSet(doc.uri, emptySet()) ?: emptySet()
            val bmArr = org.json.JSONArray()
            bmRaw.mapNotNull { it.toIntOrNull() }.sorted().forEach { bmArr.put(it) }
            itemsArr.put(
                JSONObject()
                    .put("title", doc.title)
                    .put("page", doc.currentPage)
                    .put("total_pages", doc.totalPages)
                    .put("favorite", doc.favorite)
                    .put("bookmarks", bmArr)
                    .put("updated_at", doc.lastOpenedMs)
            )
        }
        val payload = JSONObject().put("items", itemsArr).toString().toByteArray(Charsets.UTF_8)
        val conn = (URL("$base/api/companion/sync").openConnection() as HttpURLConnection).apply {
            connectTimeout = 3500
            readTimeout = 5000
            requestMethod = "POST"
            doOutput = true
            setRequestProperty("Content-Type", "application/json; charset=utf-8")
            if (token.isNotEmpty()) setRequestProperty("X-Pdfm-Token", token)
        }
        try {
            conn.outputStream.use { it.write(payload) }
            if (conn.responseCode !in 200..299) {
                throw IllegalStateException("Sync failed (HTTP ${conn.responseCode})")
            }
            val body = conn.inputStream.bufferedReader(Charsets.UTF_8).use { it.readText() }
            val merged = JSONObject(body).optJSONArray("items") ?: return 0
            val byTitle = HashMap<String, RecentDoc>()
            for (d in localDocs) byTitle.putIfAbsent(d.title.lowercase(), d)
            val posPrefs = context.getSharedPreferences("zpdf_offline_pos", Context.MODE_PRIVATE)
            var updatedCount = 0
            for (i in 0 until merged.length()) {
                val o = merged.optJSONObject(i) ?: continue
                val t = o.optString("title", "").lowercase()
                val local = byTitle[t] ?: continue
                val remotePage = o.optInt("page", local.currentPage)
                val remoteTotal = o.optInt("total_pages", local.totalPages)
                val remoteUpdated = o.optLong("updated_at", 0L)
                var changed = false
                if (remoteUpdated > local.lastOpenedMs && remotePage != local.currentPage) {
                    posPrefs.edit().putInt(local.uri, remotePage).apply()
                    RecentDocsStore.updateProgress(context, local.uri, remotePage, maxOf(local.totalPages, remoteTotal))
                    changed = true
                }
                if (o.has("favorite") && remoteUpdated > local.lastOpenedMs) {
                    val remoteFav = o.optBoolean("favorite", local.isFavorite)
                    if (remoteFav != local.isFavorite) {
                        RecentDocsStore.toggleFavorite(context, local.uri)
                        changed = true
                    }
                }
                val remoteBms = o.optJSONArray("bookmarks")
                if (remoteBms != null && remoteBms.length() > 0) {
                    val curSet = (bmPrefs.getStringSet(local.uri, emptySet()) ?: emptySet()).toMutableSet()
                    val beforeSize = curSet.size
                    for (j in 0 until remoteBms.length()) {
                        val p = remoteBms.optInt(j, -1)
                        if (p >= 0) curSet.add(p.toString())
                    }
                    if (curSet.size > beforeSize) {
                        bmPrefs.edit().putStringSet(local.uri, curSet).apply()
                        changed = true
                    }
                }
                if (changed) updatedCount++
            }
            return updatedCount
        } finally {
            conn.disconnect()
        }
    }
}

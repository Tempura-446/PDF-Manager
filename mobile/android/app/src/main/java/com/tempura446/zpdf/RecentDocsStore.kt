// Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE.
package com.tempura446.zpdf

import android.content.Context
import android.graphics.Bitmap
import android.graphics.BitmapFactory
import org.json.JSONArray
import org.json.JSONObject
import java.io.File
import java.io.FileOutputStream
import java.security.MessageDigest

/**
 * Persistent bookshelf store for recently opened offline documents (PDF, CBZ, Image, Text/MD),
 * including reading progress, favorites, and cached cover thumbnails.
 */
data class RecentDoc(
    val uri: String,
    val title: String,
    val format: String, // "PDF", "CBZ", "IMG", "TXT"
    val lastOpenedMs: Long,
    val currentPage: Int = 0,
    val totalPages: Int = 0,
    val favorite: Boolean = false,
)

object RecentDocsStore {
    private const val PREFS_NAME = "zpdf_recent_docs_v1"
    private const val KEY_ITEMS = "items"
    private const val MAX_ITEMS = 60

    private fun prefs(context: Context) =
        context.applicationContext.getSharedPreferences(PREFS_NAME, Context.MODE_PRIVATE)

    @Synchronized
    fun list(context: Context): List<RecentDoc> {
        val raw = prefs(context).getString(KEY_ITEMS, "[]") ?: "[]"
        val out = ArrayList<RecentDoc>()
        try {
            val arr = JSONArray(raw)
            for (i in 0 until arr.length()) {
                val o = arr.optJSONObject(i) ?: continue
                val uri = o.optString("uri", "")
                if (uri.isBlank()) continue
                out.add(
                    RecentDoc(
                        uri = uri,
                        title = o.optString("title", "Document"),
                        format = o.optString("format", "PDF"),
                        lastOpenedMs = o.optLong("lastOpenedMs", 0L),
                        currentPage = o.optInt("currentPage", 0),
                        totalPages = o.optInt("totalPages", 0),
                        favorite = o.optBoolean("favorite", false),
                    )
                )
            }
        } catch (_: Exception) {
            // Ignore corrupted prefs gracefully
        }
        return out.sortedByDescending { it.lastOpenedMs }
    }

    @Synchronized
    private fun save(context: Context, docs: List<RecentDoc>) {
        val arr = JSONArray()
        for (doc in docs.take(MAX_ITEMS)) {
            arr.put(
                JSONObject().apply {
                    put("uri", doc.uri)
                    put("title", doc.title)
                    put("format", doc.format)
                    put("lastOpenedMs", doc.lastOpenedMs)
                    put("currentPage", doc.currentPage)
                    put("totalPages", doc.totalPages)
                    put("favorite", doc.favorite)
                }
            )
        }
        prefs(context).edit().putString(KEY_ITEMS, arr.toString()).apply()
    }

    @Synchronized
    fun recordOpen(
        context: Context,
        uri: String,
        title: String,
        format: String,
        currentPage: Int = 0,
        totalPages: Int = 0,
    ) {
        val existing = list(context).toMutableList()
        val prev = existing.firstOrNull { it.uri == uri }
        existing.removeAll { it.uri == uri }
        existing.add(
            0,
            RecentDoc(
                uri = uri,
                title = title.ifBlank { prev?.title ?: "Document" },
                format = format.ifBlank { prev?.format ?: "PDF" },
                lastOpenedMs = System.currentTimeMillis(),
                currentPage = if (totalPages > 0) currentPage else (prev?.currentPage ?: 0),
                totalPages = if (totalPages > 0) totalPages else (prev?.totalPages ?: 0),
                favorite = prev?.favorite ?: false,
            )
        )
        save(context, existing)
    }

    @Synchronized
    fun updateProgress(context: Context, uri: String, currentPage: Int, totalPages: Int) {
        val existing = list(context).toMutableList()
        val idx = existing.indexOfFirst { it.uri == uri }
        if (idx < 0) return
        val cur = existing[idx]
        existing[idx] = cur.copy(
            currentPage = currentPage.coerceAtLeast(0),
            totalPages = totalPages.coerceAtLeast(0),
            lastOpenedMs = System.currentTimeMillis(),
        )
        save(context, existing)
    }

    @Synchronized
    fun toggleFavorite(context: Context, uri: String): Boolean {
        val existing = list(context).toMutableList()
        val idx = existing.indexOfFirst { it.uri == uri }
        if (idx < 0) return false
        val nextFav = !existing[idx].favorite
        existing[idx] = existing[idx].copy(favorite = nextFav)
        save(context, existing)
        return nextFav
    }

    @Synchronized
    fun remove(context: Context, uri: String) {
        val existing = list(context).filterNot { it.uri == uri }
        save(context, existing)
        try {
            thumbFile(context, uri).delete()
        } catch (_: Exception) {
        }
    }

    @Synchronized
    fun clearAll(context: Context) {
        save(context, emptyList())
        try {
            File(context.applicationContext.filesDir, "zpdf_thumbs").deleteRecursively()
        } catch (_: Exception) {
        }
    }

    fun thumbFile(context: Context, uri: String): File {
        val dir = File(context.applicationContext.filesDir, "zpdf_thumbs")
        if (!dir.exists()) dir.mkdirs()
        val digest = MessageDigest.getInstance("SHA-256").digest(uri.toByteArray(Charsets.UTF_8))
        val hex = digest.take(12).joinToString("") { "%02x".format(it) }
        return File(dir, "$hex.jpg")
    }

    fun saveThumbnail(context: Context, uri: String, bitmap: Bitmap) {
        try {
            val maxW = 240
            val scale = if (bitmap.width > maxW) maxW.toFloat() / bitmap.width.toFloat() else 1f
            val w = (bitmap.width * scale).toInt().coerceAtLeast(1)
            val h = (bitmap.height * scale).toInt().coerceAtLeast(1)
            val scaled = if (scale < 1f) Bitmap.createScaledBitmap(bitmap, w, h, true) else bitmap
            FileOutputStream(thumbFile(context, uri)).use { out ->
                scaled.compress(Bitmap.CompressFormat.JPEG, 82, out)
            }
            if (scaled !== bitmap) scaled.recycle()
        } catch (_: Exception) {
            // Non-critical thumbnail cache failure
        }
    }

    fun loadThumbnail(context: Context, uri: String): Bitmap? {
        val f = thumbFile(context, uri)
        if (!f.isFile) return null
        return try {
            BitmapFactory.decodeFile(f.absolutePath)
        } catch (_: Exception) {
            null
        }
    }
}

// Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE.
package com.tempura446.zpdf

import android.content.Context
import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.Matrix
import android.graphics.Paint
import android.graphics.pdf.PdfRenderer
import android.net.Uri
import android.os.ParcelFileDescriptor
import android.provider.OpenableColumns
import android.text.Layout
import android.text.StaticLayout
import android.text.TextPaint
import android.util.LruCache
import java.io.Closeable
import java.io.File
import java.io.FileOutputStream
import java.util.zip.ZipEntry
import java.util.zip.ZipFile
import kotlin.math.max
import kotlin.math.min

/**
 * Unified 100% offline Android document engine supporting:
 * - PDF (native C++ PdfRenderer)
 * - CBZ comic/manga archives (natural page sort + safe streaming)
 * - Images (PNG/JPG/WEBP/BMP)
 * - Text & Markdown (.txt/.md/.csv/.json/.log) paginated onto crisp pages
 */
interface OfflineDocument : Closeable {
    val title: String
    val formatBadge: String
    val pageCount: Int
    fun renderPage(index: Int, targetWidthPx: Int, cropMargins: Boolean = false, rotationDeg: Int = 0): Bitmap?
}

/**
 * Memory-bounded LruCache for rendered page bitmaps so continuous scroll & page turns are instant.
 */
class PageBitmapCache(maxBytes: Int = defaultBudgetBytes()) {
    private val cache = object : LruCache<String, Bitmap>(maxBytes) {
        override fun sizeOf(key: String, value: Bitmap): Int = value.allocationByteCount.coerceAtLeast(1)
    }

    fun key(pageIndex: Int, widthBucket: Int, crop: Boolean, rot: Int): String =
        "$pageIndex:$widthBucket:${if (crop) 1 else 0}:$rot"

    fun get(k: String): Bitmap? = cache.get(k)?.takeIf { !it.isRecycled }

    fun put(k: String, bmp: Bitmap) {
        if (!bmp.isRecycled) cache.put(k, bmp)
    }

    fun clear() {
        cache.evictAll()
    }

    companion object {
        private fun defaultBudgetBytes(): Int {
            val maxHeap = Runtime.getRuntime().maxMemory().coerceAtLeast(64L * 1024L * 1024L)
            return (maxHeap / 6L).coerceIn(24L * 1024L * 1024L, 96L * 1024L * 1024L).toInt()
        }
    }
}

object DocumentOpener {
    fun queryDisplayName(context: Context, uri: Uri): String {
        try {
            context.contentResolver.query(uri, arrayOf(OpenableColumns.DISPLAY_NAME), null, null, null)?.use { c ->
                if (c.moveToFirst()) {
                    val name = c.getString(0)
                    if (!name.isNullOrBlank()) return name
                }
            }
        } catch (_: Exception) {
        }
        return uri.lastPathSegment?.substringAfterLast('/')?.ifBlank { "document.pdf" } ?: "document.pdf"
    }

    fun detectFormat(context: Context, uri: Uri, displayName: String): String {
        val ext = displayName.substringAfterLast('.', "").lowercase()
        val mime = try {
            context.contentResolver.getType(uri)?.lowercase() ?: ""
        } catch (_: Exception) {
            ""
        }
        return when {
            ext == "pdf" || mime == "application/pdf" -> "PDF"
            ext == "cbz" || mime.contains("comicbook") || mime.contains("cbz") -> "CBZ"
            ext in setOf("jpg", "jpeg", "png", "webp", "bmp", "gif") || mime.startsWith("image/") -> "IMG"
            ext in setOf("txt", "md", "markdown", "csv", "tsv", "json", "xml", "yaml", "yml", "log") ||
                mime.startsWith("text/") || mime == "application/json" -> "TXT"
            else -> "PDF"
        }
    }

    fun open(context: Context, uri: Uri): OfflineDocument {
        val name = queryDisplayName(context, uri)
        val fmt = detectFormat(context, uri, name)
        return when (fmt) {
            "CBZ" -> CbzOfflineDocument.open(context, uri, name)
            "IMG" -> ImageOfflineDocument.open(context, uri, name)
            "TXT" -> TextOfflineDocument.open(context, uri, name)
            else -> PdfOfflineDocument.open(context, uri, name)
        }
    }
}

internal fun applyTransformations(src: Bitmap, cropMargins: Boolean, rotationDeg: Int): Bitmap {
    var bmp = src
    if (cropMargins) {
        bmp = autoCropWhiteMargins(bmp)
    }
    val rot = ((rotationDeg % 360) + 360) % 360
    if (rot != 0) {
        val m = Matrix().apply { postRotate(rot.toFloat()) }
        val rotated = Bitmap.createBitmap(bmp, 0, 0, bmp.width, bmp.height, m, true)
        if (rotated !== bmp && bmp !== src) bmp.recycle()
        bmp = rotated
    }
    return bmp
}

/**
 * Fast border luminance scan that trims excess white margins around scanned/academic pages.
 */
private fun autoCropWhiteMargins(src: Bitmap): Bitmap {
    val w = src.width
    val h = src.height
    if (w < 64 || h < 64) return src
    val step = max(2, min(w, h) / 140)
    var left = w
    var right = 0
    var top = h
    var bottom = 0
    val threshold = 242

    var y = 0
    while (y < h) {
        var x = 0
        while (x < w) {
            val px = src.getPixel(x, y)
            val r = (px shr 16) and 0xFF
            val g = (px shr 8) and 0xFF
            val b = px and 0xFF
            if (r < threshold || g < threshold || b < threshold) {
                if (x < left) left = x
                if (x > right) right = x
                if (y < top) top = y
                if (y > bottom) bottom = y
            }
            x += step
        }
        y += step
    }

    if (left >= right || top >= bottom) return src
    val padX = max(12, (w * 0.025f).toInt())
    val padY = max(12, (h * 0.025f).toInt())
    val x0 = (left - padX).coerceAtLeast(0)
    val y0 = (top - padY).coerceAtLeast(0)
    val x1 = (right + padX).coerceAtMost(w)
    val y1 = (bottom + padY).coerceAtMost(h)
    val cw = x1 - x0
    val ch = y1 - y0
    // Only crop if we actually remove meaningful whitespace (>6%)
    if (cw <= 32 || ch <= 32 || (cw >= w * 0.94f && ch >= h * 0.94f)) return src
    return Bitmap.createBitmap(src, x0, y0, cw, ch)
}

class PdfOfflineDocument private constructor(
    override val title: String,
    private val cacheFile: File,
    private val pfd: ParcelFileDescriptor,
    private val renderer: PdfRenderer,
) : OfflineDocument {
    private val lock = Any()
    override val formatBadge: String = "PDF"
    override val pageCount: Int get() = synchronized(lock) { renderer.pageCount }

    override fun renderPage(index: Int, targetWidthPx: Int, cropMargins: Boolean, rotationDeg: Int): Bitmap? {
        val raw = synchronized(lock) {
            if (index !in 0 until renderer.pageCount) return null
            val page = renderer.openPage(index)
            try {
                val safeW = targetWidthPx.coerceIn(180, 3200)
                val scale = safeW.toFloat() / max(1, page.width).toFloat()
                val bmpW = max(1, (page.width * scale).toInt())
                val bmpH = max(1, (page.height * scale).toInt()).coerceAtMost(4800)
                val out = Bitmap.createBitmap(bmpW, bmpH, Bitmap.Config.ARGB_8888)
                out.eraseColor(Color.WHITE)
                page.render(out, null, null, PdfRenderer.Page.RENDER_MODE_FOR_DISPLAY)
                out
            } finally {
                page.close()
            }
        }
        val transformed = applyTransformations(raw, cropMargins, rotationDeg)
        if (transformed !== raw) raw.recycle()
        return transformed
    }

    override fun close() {
        synchronized(lock) {
            try { renderer.close() } catch (_: Exception) {}
            try { pfd.close() } catch (_: Exception) {}
            try { cacheFile.delete() } catch (_: Exception) {}
        }
    }

    companion object {
        fun open(context: Context, uri: Uri, title: String): PdfOfflineDocument {
            val cacheFile = File(context.cacheDir, "offline_doc_${System.nanoTime()}.pdf")
            context.contentResolver.openInputStream(uri)?.use { input ->
                FileOutputStream(cacheFile).use { output -> input.copyTo(output, bufferSize = 65536) }
            } ?: throw IllegalStateException("Cannot read selected PDF")
            val pfd = ParcelFileDescriptor.open(cacheFile, ParcelFileDescriptor.MODE_READ_ONLY)
            val renderer = try {
                PdfRenderer(pfd)
            } catch (e: Exception) {
                try { pfd.close() } catch (_: Exception) {}
                try { cacheFile.delete() } catch (_: Exception) {}
                throw e
            }
            return PdfOfflineDocument(title, cacheFile, pfd, renderer)
        }
    }
}

class CbzOfflineDocument private constructor(
    override val title: String,
    private val cacheFile: File,
    private val zip: ZipFile,
    private val entries: List<ZipEntry>,
) : OfflineDocument {
    private val lock = Any()
    override val formatBadge: String = "CBZ"
    override val pageCount: Int get() = entries.size

    override fun renderPage(index: Int, targetWidthPx: Int, cropMargins: Boolean, rotationDeg: Int): Bitmap? {
        if (index !in entries.indices) return null
        val bytes = synchronized(lock) {
            zip.getInputStream(entries[index]).use { it.readBytes() }
        }
        val opts = BitmapFactory.Options().apply { inJustDecodeBounds = true }
        BitmapFactory.decodeByteArray(bytes, 0, bytes.size, opts)
        var sample = 1
        val target = targetWidthPx.coerceIn(180, 3200)
        while (opts.outWidth / (sample * 2) >= target) {
            sample *= 2
        }
        val decOpts = BitmapFactory.Options().apply { inSampleSize = sample }
        val raw = BitmapFactory.decodeByteArray(bytes, 0, bytes.size, decOpts) ?: return null
        val transformed = applyTransformations(raw, cropMargins, rotationDeg)
        if (transformed !== raw) raw.recycle()
        return transformed
    }

    override fun close() {
        synchronized(lock) {
            try { zip.close() } catch (_: Exception) {}
            try { cacheFile.delete() } catch (_: Exception) {}
        }
    }

    companion object {
        private val IMG_EXTS = setOf("jpg", "jpeg", "png", "webp", "bmp", "gif")
        private val NUM_SPLIT = Regex("(\\d+|\\D+)")

        private fun naturalKey(s: String): List<String> =
            NUM_SPLIT.findAll(s.lowercase()).map { m ->
                val v = m.value
                if (v[0].isDigit()) v.padStart(12, '0') else v
            }.toList()

        fun open(context: Context, uri: Uri, title: String): CbzOfflineDocument {
            val cacheFile = File(context.cacheDir, "offline_cbz_${System.nanoTime()}.cbz")
            context.contentResolver.openInputStream(uri)?.use { input ->
                FileOutputStream(cacheFile).use { output -> input.copyTo(output, bufferSize = 65536) }
            } ?: throw IllegalStateException("Cannot read selected CBZ archive")
            val zip = ZipFile(cacheFile)
            val entries = zip.entries().asSequence()
                .filter { !it.isDirectory && !it.name.startsWith("__MACOSX/") }
                .filter { it.name.substringAfterLast('.', "").lowercase() in IMG_EXTS }
                .sortedWith(Comparator { a, b ->
                    val ka = naturalKey(a.name)
                    val kb = naturalKey(b.name)
                    for (i in 0 until min(ka.size, kb.size)) {
                        val c = ka[i].compareTo(kb[i])
                        if (c != 0) return@Comparator c
                    }
                    ka.size.compareTo(kb.size)
                })
                .toList()
            if (entries.isEmpty()) {
                try { zip.close() } catch (_: Exception) {}
                try { cacheFile.delete() } catch (_: Exception) {}
                throw IllegalStateException("CBZ archive contains no images")
            }
            return CbzOfflineDocument(title, cacheFile, zip, entries)
        }
    }
}

class ImageOfflineDocument private constructor(
    override val title: String,
    private val rawBytes: ByteArray,
) : OfflineDocument {
    override val formatBadge: String = "IMG"
    override val pageCount: Int = 1

    override fun renderPage(index: Int, targetWidthPx: Int, cropMargins: Boolean, rotationDeg: Int): Bitmap? {
        if (index != 0) return null
        val opts = BitmapFactory.Options().apply { inJustDecodeBounds = true }
        BitmapFactory.decodeByteArray(rawBytes, 0, rawBytes.size, opts)
        var sample = 1
        val target = targetWidthPx.coerceIn(180, 3200)
        while (opts.outWidth / (sample * 2) >= target) sample *= 2
        val raw = BitmapFactory.decodeByteArray(
            rawBytes, 0, rawBytes.size,
            BitmapFactory.Options().apply { inSampleSize = sample }
        ) ?: return null
        val transformed = applyTransformations(raw, cropMargins, rotationDeg)
        if (transformed !== raw) raw.recycle()
        return transformed
    }

    override fun close() {}

    companion object {
        fun open(context: Context, uri: Uri, title: String): ImageOfflineDocument {
            val bytes = context.contentResolver.openInputStream(uri)?.use { it.readBytes() }
                ?: throw IllegalStateException("Cannot read image")
            return ImageOfflineDocument(title, bytes)
        }
    }
}

class TextOfflineDocument private constructor(
    override val title: String,
    private val pages: List<String>,
) : OfflineDocument {
    override val formatBadge: String = "TXT"
    override val pageCount: Int get() = pages.size

    override fun renderPage(index: Int, targetWidthPx: Int, cropMargins: Boolean, rotationDeg: Int): Bitmap? {
        if (index !in pages.indices) return null
        val w = targetWidthPx.coerceIn(360, 2400)
        val h = (w * 1.414f).toInt()
        val pad = (w * 0.07f).toInt()
        val bmp = Bitmap.createBitmap(w, h, Bitmap.Config.ARGB_8888)
        val canvas = Canvas(bmp)
        canvas.drawColor(Color.WHITE)

        val paint = TextPaint(Paint.ANTI_ALIAS_FLAG).apply {
            color = Color.parseColor("#111827")
            textSize = (w * 0.028f).coerceIn(14f, 46f)
        }
        val contentW = max(100, w - pad * 2)
        val layout = StaticLayout.Builder
            .obtain(pages[index], 0, pages[index].length, paint, contentW)
            .setAlignment(Layout.Alignment.ALIGN_NORMAL)
            .setLineSpacing(4f, 1.25f)
            .build()
        canvas.save()
        canvas.translate(pad.toFloat(), pad.toFloat())
        layout.draw(canvas)
        canvas.restore()

        val transformed = applyTransformations(bmp, cropMargins, rotationDeg)
        if (transformed !== bmp) bmp.recycle()
        return transformed
    }

    override fun close() {}

    companion object {
        fun open(context: Context, uri: Uri, title: String): TextOfflineDocument {
            val text = context.contentResolver.openInputStream(uri)?.use {
                it.bufferedReader(Charsets.UTF_8).readText()
            } ?: throw IllegalStateException("Cannot read text document")
            val lines = text.replace("\r\n", "\n").split("\n")
            val linesPerPage = 42
            val chunks = ArrayList<String>()
            var i = 0
            while (i < lines.size) {
                val end = min(lines.size, i + linesPerPage)
                chunks.add(lines.subList(i, end).joinToString("\n"))
                i = end
            }
            if (chunks.isEmpty()) chunks.add("(Empty document)")
            return TextOfflineDocument(title, chunks)
        }
    }
}

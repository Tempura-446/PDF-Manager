// Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE.
package com.tempura446.zpdf

import android.content.Context
import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.Matrix
import android.graphics.Paint
import android.graphics.Typeface
import android.graphics.pdf.PdfRenderer
import android.net.Uri
import android.os.ParcelFileDescriptor
import android.provider.OpenableColumns
import android.text.Layout
import android.text.SpannableStringBuilder
import android.text.Spanned
import android.text.StaticLayout
import android.text.TextPaint
import android.text.style.RelativeSizeSpan
import android.text.style.StyleSpan
import android.util.LruCache
import com.tom_roush.pdfbox.android.PDFBoxResourceLoader
import com.tom_roush.pdfbox.pdmodel.PDDocument
import com.tom_roush.pdfbox.pdmodel.encryption.InvalidPasswordException
import com.tom_roush.pdfbox.pdmodel.interactive.documentnavigation.outline.PDOutlineItem
import com.tom_roush.pdfbox.text.PDFTextStripper
import java.io.ByteArrayInputStream
import java.io.Closeable
import java.io.File
import java.io.FileOutputStream
import java.net.URLDecoder
import java.util.concurrent.atomic.AtomicBoolean
import java.util.zip.ZipEntry
import java.util.zip.ZipFile
import javax.xml.parsers.DocumentBuilderFactory
import kotlin.math.max
import kotlin.math.min
import kotlin.math.sqrt

data class TocEntry(
    val title: String,
    val pageIndex: Int,
    val level: Int,
)

data class SearchHit(
    val pageIndex: Int,
    val snippet: String,
    val matchCount: Int,
)

class PdfPasswordRequiredException(val wrongPassword: Boolean = false) :
    Exception(if (wrongPassword) "Incorrect password" else "Password required to open this PDF")

/**
 * Unified 100% offline Android document engine supporting:
 * - PDF (native C++ PdfRenderer + PDFBox-Android for search, TOC/outline, text copy & password unlock)
 * - CBZ comic/manga archives (natural page sort + safe streaming)
 * - Images (PNG/JPG/WEBP/BMP)
 * - Text & Markdown (.txt/.md/.csv/.json/.log) paginated onto crisp pages with Markdown TOC & search
 */
interface OfflineDocument : Closeable {
    val title: String
    val formatBadge: String
    val pageCount: Int
    fun renderPage(index: Int, targetWidthPx: Int, cropMargins: Boolean = false, rotationDeg: Int = 0): Bitmap?
    fun renderPageForPrint(index: Int, targetWidthPx: Int, rotationDeg: Int = 0): Bitmap? =
        renderPage(index, targetWidthPx, cropMargins = false, rotationDeg = rotationDeg)
    fun extractPageText(index: Int): String = ""
    fun getTableOfContents(): List<TocEntry> = emptyList()
    fun searchText(query: String, maxHits: Int = 80): List<SearchHit> = emptyList()
    fun copyPrintablePdfTo(out: java.io.OutputStream): Boolean = false
    fun copyPrintablePdfPagesTo(pageIndices: List<Int>, out: java.io.OutputStream): Boolean = false
    fun trimMemory() {}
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

    fun trimToHalf() {
        val target = (cache.size() / 2).coerceAtLeast(0)
        cache.trimToSize(target)
    }

    companion object {
        private fun defaultBudgetBytes(): Int {
            val maxHeap = Runtime.getRuntime().maxMemory().coerceAtLeast(64L * 1024L * 1024L)
            return (maxHeap / 6L).coerceIn(24L * 1024L * 1024L, 96L * 1024L * 1024L).toInt()
        }
    }
}

object DocumentOpener {
    private val pdfBoxReady = AtomicBoolean(false)

    internal fun ensurePdfBox(context: Context) {
        if (pdfBoxReady.compareAndSet(false, true)) {
            try {
                PDFBoxResourceLoader.init(context.applicationContext)
            } catch (_: Exception) {
                pdfBoxReady.set(false)
            }
        }
    }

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
        val lowerName = displayName.lowercase()
        val ext = lowerName.substringAfterLast('.', "")
        val mime = try {
            context.contentResolver.getType(uri)?.lowercase() ?: ""
        } catch (_: Exception) {
            ""
        }
        return when {
            lowerName.endsWith(".fb2.zip") || ext == "fb2" || mime.contains("fictionbook") -> "FB2"
            ext == "pdf" || mime == "application/pdf" -> "PDF"
            ext == "epub" || mime == "application/epub+zip" -> "EPUB"
            ext == "docx" || mime == "application/vnd.openxmlformats-officedocument.wordprocessingml.document" -> "DOCX"
            ext == "cbz" || mime.contains("comicbook") || mime.contains("cbz") -> "CBZ"
            ext in setOf("jpg", "jpeg", "png", "webp", "bmp", "gif") || mime.startsWith("image/") -> "IMG"
            ext in setOf("txt", "md", "markdown", "csv", "tsv", "json", "xml", "yaml", "yml", "log") ||
                mime.startsWith("text/") || mime == "application/json" -> "TXT"
            else -> "PDF"
        }
    }

    fun open(context: Context, uri: Uri, password: String? = null): OfflineDocument {
        val name = queryDisplayName(context, uri)
        val fmt = detectFormat(context, uri, name)
        return when (fmt) {
            "EPUB" -> EpubOfflineDocument.open(context, uri, name)
            "FB2" -> Fb2OfflineDocument.open(context, uri, name)
            "DOCX" -> DocxOfflineDocument.open(context, uri, name)
            "CBZ" -> CbzOfflineDocument.open(context, uri, name)
            "IMG" -> ImageOfflineDocument.open(context, uri, name)
            "TXT" -> TextOfflineDocument.open(context, uri, name)
            else -> PdfOfflineDocument.open(context, uri, name, password)
        }
    }
}

internal fun buildSnippet(fullText: String, query: String): Pair<String, Int>? {
    val q = query.trim()
    if (q.isEmpty()) return null
    val lower = fullText.lowercase()
    val qLower = q.lowercase()
    val firstIdx = lower.indexOf(qLower)
    if (firstIdx < 0) return null

    var count = 0
    var pos = firstIdx
    while (pos >= 0) {
        count++
        pos = lower.indexOf(qLower, pos + qLower.length)
    }

    val start = max(0, min(fullText.length, firstIdx - 48))
    val end = max(start, min(fullText.length, firstIdx + q.length + 72))
    val raw = fullText.substring(start, end).replace(Regex("\\s+"), " ").trim()
    val prefix = if (start > 0) "…" else ""
    val suffix = if (end < fullText.length) "…" else ""
    return Pair("$prefix$raw$suffix", count)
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
    val pixels = IntArray(w * h)
    src.getPixels(pixels, 0, w, 0, 0, w, h)

    var y = 0
    while (y < h) {
        val rowOff = y * w
        var x = 0
        while (x < w) {
            val px = pixels[rowOff + x]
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
    if (cw <= 32 || ch <= 32 || (cw >= w * 0.94f && ch >= h * 0.94f)) return src
    return Bitmap.createBitmap(src, x0, y0, cw, ch)
}

class PdfOfflineDocument private constructor(
    private val appContext: Context,
    override val title: String,
    private val cacheFile: File,
    private val pfd: ParcelFileDescriptor,
    private val renderer: PdfRenderer,
) : OfflineDocument {
    private val renderLock = Any()
    private val textLock = Any()
    @Volatile
    private var closed = false
    private var pdDoc: PDDocument? = null
    private val pageTextCache = object : LinkedHashMap<Int, String>(128, 0.75f, true) {
        override fun removeEldestEntry(eldest: MutableMap.MutableEntry<Int, String>?): Boolean = size > 120
    }
    private var tocCache: List<TocEntry>? = null

    override val formatBadge: String = "PDF"
    override val pageCount: Int get() = synchronized(renderLock) { if (closed) 0 else renderer.pageCount }

    override fun renderPage(index: Int, targetWidthPx: Int, cropMargins: Boolean, rotationDeg: Int): Bitmap? {
        val raw = synchronized(renderLock) {
            if (closed || index !in 0 until renderer.pageCount) return null
            val page = renderer.openPage(index)
            try {
                val safeW = targetWidthPx.coerceIn(180, 3840)
                val pw = max(1, page.width).toFloat()
                val ph = max(1, page.height).toFloat()
                val scale = min(safeW.toFloat() / pw, 5400f / ph)
                val bmpW = max(1, (pw * scale).toInt())
                val bmpH = max(1, (ph * scale).toInt())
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

    override fun renderPageForPrint(index: Int, targetWidthPx: Int, rotationDeg: Int): Bitmap? {
        val raw = synchronized(renderLock) {
            if (closed || index !in 0 until renderer.pageCount) return null
            val page = renderer.openPage(index)
            try {
                val safeW = targetWidthPx.coerceIn(300, 5100)
                val pw = max(1, page.width).toFloat()
                val ph = max(1, page.height).toFloat()
                val maxDim = 7020f
                val maxPixels = 26_000_000.0
                val baseScale = min(
                    min(safeW.toFloat() / pw, maxDim / max(pw, ph)),
                    sqrt(maxPixels / (pw.toDouble() * ph.toDouble())).toFloat(),
                )
                fun renderAt(scale: Float): Bitmap {
                    val bmpW = max(1, (pw * scale).toInt())
                    val bmpH = max(1, (ph * scale).toInt())
                    val out = Bitmap.createBitmap(bmpW, bmpH, Bitmap.Config.ARGB_8888)
                    try {
                        out.eraseColor(Color.WHITE)
                        page.render(out, null, null, PdfRenderer.Page.RENDER_MODE_FOR_PRINT)
                        return out
                    } catch (e: Throwable) {
                        if (!out.isRecycled) out.recycle()
                        throw e
                    }
                }
                try {
                    renderAt(baseScale)
                } catch (_: OutOfMemoryError) {
                    try {
                        renderAt(baseScale * 0.7f)
                    } catch (_: OutOfMemoryError) {
                        null
                    }
                }
            } finally {
                page.close()
            }
        } ?: return null
        val transformed = applyTransformations(raw, cropMargins = false, rotationDeg = rotationDeg)
        if (transformed !== raw) raw.recycle()
        return transformed
    }

    private fun ensurePdDocLocked(): PDDocument? {
        if (closed) return null
        if (pdDoc != null) return pdDoc
        if (!cacheFile.isFile) return null
        return try {
            DocumentOpener.ensurePdfBox(appContext)
            pdDoc = PDDocument.load(cacheFile)
            pdDoc
        } catch (_: Exception) {
            null
        }
    }

    override fun extractPageText(index: Int): String {
        if (closed || index !in 0 until pageCount) return ""
        synchronized(textLock) {
            if (closed) return ""
            pageTextCache[index]?.let { return it }
            val doc = ensurePdDocLocked() ?: return ""
            val txt = try {
                val stripper = PDFTextStripper().apply {
                    startPage = index + 1
                    endPage = index + 1
                    sortByPosition = true
                }
                (stripper.getText(doc) ?: "").trim()
            } catch (_: Exception) {
                ""
            }
            pageTextCache[index] = txt
            return txt
        }
    }

    override fun getTableOfContents(): List<TocEntry> {
        synchronized(textLock) {
            tocCache?.let { return it }
            val doc = ensurePdDocLocked() ?: return emptyList()
            val outline = doc.documentCatalog?.documentOutline
            val out = ArrayList<TocEntry>()
            if (outline != null) {
                fun walk(item: PDOutlineItem?, level: Int) {
                    var cur = item
                    while (cur != null && out.size < 400) {
                        val label = (cur.title ?: "").trim()
                        if (label.isNotEmpty()) {
                            val pageIdx = try {
                                val destPage = cur.findDestinationPage(doc)
                                if (destPage != null) doc.pages.indexOf(destPage) else -1
                            } catch (_: Exception) {
                                -1
                            }
                            if (pageIdx in 0 until pageCount) {
                                out.add(TocEntry(label, pageIdx, level))
                            }
                        }
                        if (cur.hasChildren()) {
                            walk(cur.firstChild, min(level + 1, 4))
                        }
                        cur = cur.nextSibling
                    }
                }
                walk(outline.firstChild, 0)
            }
            tocCache = out
            return out
        }
    }

    override fun searchText(query: String, maxHits: Int): List<SearchHit> {
        val q = query.trim()
        if (q.isEmpty()) return emptyList()
        val hits = ArrayList<SearchHit>()
        val total = pageCount
        synchronized(textLock) {
            if (closed) return emptyList()
            val doc = ensurePdDocLocked()
            val stripper = if (doc != null) PDFTextStripper().apply { sortByPosition = true } else null
            for (i in 0 until total) {
                if (closed || hits.size >= maxHits) break
                val cached = pageTextCache[i]
                val txt = if (cached != null) {
                    cached
                } else if (doc != null && stripper != null) {
                    val extracted = try {
                        stripper.startPage = i + 1
                        stripper.endPage = i + 1
                        (stripper.getText(doc) ?: "").trim()
                    } catch (_: Exception) {
                        ""
                    }
                    pageTextCache[i] = extracted
                    extracted
                } else {
                    ""
                }
                if (txt.isEmpty()) continue
                val pair = buildSnippet(txt, q)
                if (pair != null) {
                    hits.add(SearchHit(i, pair.first, pair.second))
                }
            }
        }
        return hits
    }

    override fun copyPrintablePdfTo(out: java.io.OutputStream): Boolean {
        if (closed || !cacheFile.isFile) return false
        return synchronized(renderLock) {
            if (closed || !cacheFile.isFile) return false
            cacheFile.inputStream().use { input ->
                val buf = ByteArray(65536)
                while (true) {
                    val n = input.read(buf)
                    if (n <= 0) break
                    out.write(buf, 0, n)
                }
            }
            out.flush()
            true
        }
    }

    override fun copyPrintablePdfPagesTo(pageIndices: List<Int>, out: java.io.OutputStream): Boolean {
        if (closed || !cacheFile.isFile || pageIndices.isEmpty()) return false
        return synchronized(renderLock) {
            if (closed || !cacheFile.isFile) return@synchronized false
            try {
                DocumentOpener.ensurePdfBox(appContext)
                PDDocument.load(cacheFile).use { src ->
                    PDDocument().use { dst ->
                        val copy = PdfPageCopy(src, dst)
                        val count = src.numberOfPages
                        for (idx in pageIndices) {
                            if (idx in 0 until count) copy.add(idx)
                        }
                        if (dst.numberOfPages <= 0) return@synchronized false
                        copy.finish()
                        dst.save(out)
                        out.flush()
                        true
                    }
                }
            } catch (_: Exception) {
                false
            }
        }
    }

    override fun trimMemory() {
        synchronized(textLock) {
            pageTextCache.clear()
            try { pdDoc?.close() } catch (_: Exception) {}
            pdDoc = null
        }
    }

    override fun close() {
        closed = true
        synchronized(textLock) {
            try { pdDoc?.close() } catch (_: Exception) {}
            pdDoc = null
            pageTextCache.clear()
            tocCache = null
        }
        synchronized(renderLock) {
            try { renderer.close() } catch (_: Exception) {}
            try { pfd.close() } catch (_: Exception) {}
            try { cacheFile.delete() } catch (_: Exception) {}
        }
    }

    companion object {
        fun open(context: Context, uri: Uri, title: String, password: String? = null): PdfOfflineDocument {
            val appCtx = context.applicationContext
            val rawFile = File(appCtx.cacheDir, "offline_doc_${System.nanoTime()}.pdf")
            try {
                appCtx.contentResolver.openInputStream(uri)?.use { input ->
                    FileOutputStream(rawFile).use { output -> input.copyTo(output, bufferSize = 65536) }
                } ?: throw IllegalStateException(context.getString(R.string.cant_read))
            } catch (e: Exception) {
                try { rawFile.delete() } catch (_: Exception) {}
                throw e
            }

            var activeFile = rawFile
            if (!password.isNullOrEmpty()) {
                DocumentOpener.ensurePdfBox(appCtx)
                val unlockedFile = File(appCtx.cacheDir, "offline_unlocked_${System.nanoTime()}.pdf")
                try {
                    PDDocument.load(rawFile, password).use { pd ->
                        pd.isAllSecurityToBeRemoved = true
                        pd.save(unlockedFile)
                    }
                } catch (_: InvalidPasswordException) {
                    try { rawFile.delete() } catch (_: Exception) {}
                    try { unlockedFile.delete() } catch (_: Exception) {}
                    throw PdfPasswordRequiredException(wrongPassword = true)
                } catch (e: Exception) {
                    try { rawFile.delete() } catch (_: Exception) {}
                    try { unlockedFile.delete() } catch (_: Exception) {}
                    throw e
                }
                try { rawFile.delete() } catch (_: Exception) {}
                activeFile = unlockedFile
            }

            val pfd = try {
                ParcelFileDescriptor.open(activeFile, ParcelFileDescriptor.MODE_READ_ONLY)
            } catch (e: Exception) {
                try { activeFile.delete() } catch (_: Exception) {}
                throw e
            }
            val renderer = try {
                PdfRenderer(pfd)
            } catch (_: SecurityException) {
                try { pfd.close() } catch (_: Exception) {}
                try { activeFile.delete() } catch (_: Exception) {}
                throw PdfPasswordRequiredException(wrongPassword = !password.isNullOrEmpty())
            } catch (e: Exception) {
                try { pfd.close() } catch (_: Exception) {}
                try { activeFile.delete() } catch (_: Exception) {}
                throw e
            }
            return PdfOfflineDocument(appCtx, title, activeFile, pfd, renderer)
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
    @Volatile
    private var closed = false
    override val formatBadge: String = "CBZ"
    override val pageCount: Int get() = if (closed) 0 else entries.size

    override fun renderPage(index: Int, targetWidthPx: Int, cropMargins: Boolean, rotationDeg: Int): Bitmap? {
        if (closed || index !in entries.indices) return null
        val bytes = synchronized(lock) {
            if (closed) return null
            zip.getInputStream(entries[index]).use { it.readBytes() }
        }
        val opts = BitmapFactory.Options().apply { inJustDecodeBounds = true }
        BitmapFactory.decodeByteArray(bytes, 0, bytes.size, opts)
        if (opts.outWidth <= 0 || opts.outHeight <= 0) return null
        var sample = 1
        val target = targetWidthPx.coerceIn(180, 3200)
        val maxH = 4096
        while (opts.outWidth / (sample * 2) >= target || opts.outHeight / (sample * 2) >= maxH) sample *= 2
        val raw = BitmapFactory.decodeByteArray(
            bytes, 0, bytes.size,
            BitmapFactory.Options().apply { inSampleSize = sample }
        ) ?: return null
        val transformed = applyTransformations(raw, cropMargins, rotationDeg)
        if (transformed !== raw) raw.recycle()
        return transformed
    }

    override fun close() {
        closed = true
        synchronized(lock) {
            try { zip.close() } catch (_: Exception) {}
            try { cacheFile.delete() } catch (_: Exception) {}
        }
    }

    companion object {
        private val IMG_EXTS = setOf("jpg", "jpeg", "png", "webp", "bmp", "gif")
        private val NUM_SPLIT = Regex("(\\d+|\\D+)")

        internal fun naturalKey(s: String): List<String> =
            NUM_SPLIT.findAll(s.lowercase()).map { m ->
                val v = m.value
                if (v[0].isDigit()) v.padStart(12, '0') else v
            }.toList()

        fun open(context: Context, uri: Uri, title: String): CbzOfflineDocument {
            val cacheFile = File(context.cacheDir, "offline_cbz_${System.nanoTime()}.cbz")
            var zip: ZipFile? = null
            try {
                context.contentResolver.openInputStream(uri)?.use { input ->
                    FileOutputStream(cacheFile).use { output -> input.copyTo(output, bufferSize = 65536) }
                } ?: throw IllegalStateException(context.getString(R.string.cant_read))
                val z = ZipFile(cacheFile)
                zip = z
                val entries = z.entries().asSequence()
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
                    throw IllegalStateException(context.getString(R.string.no_pictures))
                }
                return CbzOfflineDocument(title, cacheFile, z, entries)
            } catch (e: Exception) {
                try { zip?.close() } catch (_: Exception) {}
                try { cacheFile.delete() } catch (_: Exception) {}
                throw e
            }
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
        if (opts.outWidth <= 0 || opts.outHeight <= 0) return null
        var sample = 1
        val target = targetWidthPx.coerceIn(180, 3200)
        val maxH = 4096
        while (opts.outWidth / (sample * 2) >= target || opts.outHeight / (sample * 2) >= maxH) sample *= 2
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
                ?: throw IllegalStateException(context.getString(R.string.cant_read))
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

    override fun extractPageText(index: Int): String = pages.getOrNull(index) ?: ""

    override fun getTableOfContents(): List<TocEntry> {
        val out = ArrayList<TocEntry>()
        val headingRe = Regex("^(#{1,4})\\s+(.+)$")
        for ((idx, content) in pages.withIndex()) {
            for (line in content.split("\n")) {
                val m = headingRe.matchEntire(line.trim())
                if (m != null) {
                    val level = (m.groupValues[1].length - 1).coerceIn(0, 3)
                    out.add(TocEntry(m.groupValues[2].trim(), idx, level))
                }
            }
        }
        return out
    }

    override fun searchText(query: String, maxHits: Int): List<SearchHit> {
        val q = query.trim()
        if (q.isEmpty()) return emptyList()
        val hits = ArrayList<SearchHit>()
        for ((idx, content) in pages.withIndex()) {
            if (hits.size >= maxHits) break
            val pair = buildSnippet(content, q)
            if (pair != null) hits.add(SearchHit(idx, pair.first, pair.second))
        }
        return hits
    }

    override fun close() {}

    companion object {
        fun open(context: Context, uri: Uri, title: String): TextOfflineDocument {
            val text = context.contentResolver.openInputStream(uri)?.use {
                it.bufferedReader(Charsets.UTF_8).readText()
            } ?: throw IllegalStateException(context.getString(R.string.cant_read))
            val lines = text.replace("\r\n", "\n").split("\n")
            val linesPerPage = 42
            val chunks = ArrayList<String>()
            var i = 0
            while (i < lines.size) {
                val end = min(lines.size, i + linesPerPage)
                chunks.add(lines.subList(i, end).joinToString("\n"))
                i = end
            }
            if (chunks.isEmpty()) chunks.add(context.getString(R.string.empty_document))
            return TextOfflineDocument(title, chunks)
        }
    }
}

internal fun renderBookPageBitmap(
    text: String,
    pageIndex: Int,
    totalPages: Int,
    headingTitles: Set<String>,
    targetWidthPx: Int,
    cropMargins: Boolean,
    rotationDeg: Int,
): Bitmap {
    val w = targetWidthPx.coerceIn(360, 2200)
    val h = (w * 1.414f).toInt()
    val bmp = Bitmap.createBitmap(w, h, Bitmap.Config.ARGB_8888)
    bmp.eraseColor(Color.parseColor("#FDFCF8"))
    val canvas = Canvas(bmp)
    val pad = (w * 0.08f).toInt()
    val paint = TextPaint(Paint.ANTI_ALIAS_FLAG).apply {
        color = Color.parseColor("#1C1917")
        typeface = Typeface.SERIF
        textSize = (w * 0.030f).coerceIn(15f, 48f)
    }

    val span = SpannableStringBuilder(text)
    if (headingTitles.isNotEmpty()) {
        var cursor = 0
        for (para in text.split("\n\n")) {
            val idx = text.indexOf(para, cursor)
            if (idx >= 0) {
                val clean = para.trim()
                if (clean in headingTitles || clean.startsWith("Chapter ")) {
                    span.setSpan(StyleSpan(Typeface.BOLD), idx, idx + para.length, Spanned.SPAN_EXCLUSIVE_EXCLUSIVE)
                    span.setSpan(RelativeSizeSpan(1.24f), idx, idx + para.length, Spanned.SPAN_EXCLUSIVE_EXCLUSIVE)
                }
                cursor = idx + para.length
            }
        }
    }

    val contentW = max(100, w - pad * 2)
    val layout = StaticLayout.Builder
        .obtain(span, 0, span.length, paint, contentW)
        .setAlignment(Layout.Alignment.ALIGN_NORMAL)
        .setLineSpacing(5f, 1.32f)
        .build()
    canvas.save()
    canvas.translate(pad.toFloat(), pad.toFloat())
    layout.draw(canvas)
    canvas.restore()

    if (totalPages > 0) {
        val footPaint = TextPaint(Paint.ANTI_ALIAS_FLAG).apply {
            color = Color.parseColor("#78716C")
            typeface = Typeface.SERIF
            textSize = (w * 0.020f).coerceIn(11f, 28f)
            textAlign = Paint.Align.CENTER
        }
        canvas.drawText("${pageIndex + 1} / $totalPages", w / 2f, h - pad * 0.42f, footPaint)
    }

    val transformed = applyTransformations(bmp, cropMargins, rotationDeg)
    if (transformed !== bmp) bmp.recycle()
    return transformed
}

/**
 * 100% Offline EPUB e-book reader: parses container.xml -> OPF spine + nav.xhtml/toc.ncx
 * -> XHTML chapters into styled paginated pages with real chapter TOC, search, and read aloud.
 */
class EpubOfflineDocument private constructor(
    override val title: String,
    private val pages: List<String>,
    private val toc: List<TocEntry>,
    private val headingTitles: Set<String> = emptySet(),
) : OfflineDocument {
    override val formatBadge: String = "EPUB"
    override val pageCount: Int = pages.size

    override fun renderPage(index: Int, targetWidthPx: Int, cropMargins: Boolean, rotationDeg: Int): Bitmap? {
        if (index !in pages.indices) return null
        return renderBookPageBitmap(pages[index], index, pages.size, headingTitles, targetWidthPx, cropMargins, rotationDeg)
    }

    override fun extractPageText(index: Int): String = pages.getOrNull(index) ?: ""
    override fun getTableOfContents(): List<TocEntry> = toc

    override fun searchText(query: String, maxHits: Int): List<SearchHit> {
        val q = query.trim()
        if (q.isEmpty()) return emptyList()
        val hits = ArrayList<SearchHit>()
        for ((idx, content) in pages.withIndex()) {
            if (hits.size >= maxHits) break
            val pair = buildSnippet(content, q)
            if (pair != null) hits.add(SearchHit(idx, pair.first, pair.second))
        }
        return hits
    }

    override fun close() {}

    companion object {
        private val TAG_RE = Regex("<[^>]+>")
        private val BLOCK_RE = Regex("(?i)</?(p|div|br|h[1-6]|li|tr|blockquote|section|article)[^>]*>")
        private val TITLE_RE = Regex("(?is)<h[1-3][^>]*>(.*?)</h[1-3]>|<title[^>]*>(.*?)</title>")
        private val HEADING_EXTRACT_RE = Regex("(?is)<h[1-3][^>]*>(.*?)</h[1-3]>")
        private val ENTITY_RE = Regex("&([a-zA-Z]+|#[0-9]+|#x[0-9a-fA-F]+);")

        private val NAMED_ENTITIES = mapOf(
            "nbsp" to " ",
            "ensp" to " ",
            "emsp" to " ",
            "thinsp" to " ",
            "amp" to "&",
            "lt" to "<",
            "gt" to ">",
            "quot" to "\"",
            "apos" to "'",
            "mdash" to "\u2014",
            "ndash" to "\u2013",
            "hellip" to "\u2026",
            "lsquo" to "\u2018",
            "rsquo" to "\u2019",
            "sbquo" to "\u201A",
            "ldquo" to "\u201C",
            "rdquo" to "\u201D",
            "bdquo" to "\u201E",
            "laquo" to "\u00AB",
            "raquo" to "\u00BB",
            "copy" to "\u00A9",
            "reg" to "\u00AE",
            "trade" to "\u2122",
            "bull" to "\u2022",
            "middot" to "\u00B7",
            "sect" to "\u00A7",
            "deg" to "\u00B0",
            "times" to "\u00D7",
            "divide" to "\u00F7",
            "plusmn" to "\u00B1",
            "shy" to "",
        )

        internal fun decodeHtmlEntities(s: String): String {
            return ENTITY_RE.replace(s) { m ->
                val tok = m.groupValues[1]
                when {
                    tok.startsWith("#x", ignoreCase = true) -> {
                        val cp = tok.substring(2).toIntOrNull(16)
                        if (cp != null && Character.isValidCodePoint(cp)) String(Character.toChars(cp)) else m.value
                    }
                    tok.startsWith("#") -> {
                        val cp = tok.substring(1).toIntOrNull()
                        if (cp != null && Character.isValidCodePoint(cp)) String(Character.toChars(cp)) else m.value
                    }
                    else -> NAMED_ENTITIES[tok] ?: NAMED_ENTITIES[tok.lowercase()] ?: m.value
                }
            }
        }

        internal fun stripHtml(html: String): String {
            var s = html.replace(Regex("(?is)<(script|style)[^>]*>.*?</\\1>"), " ")
            s = s.replace(BLOCK_RE, "\n")
            s = s.replace(TAG_RE, "")
            s = decodeHtmlEntities(s)
            return s.lines().map { it.trim() }.filter { it.isNotEmpty() }.joinToString("\n\n")
        }

        internal fun paginateText(text: String, charsPerPage: Int = 1550): List<String> {
            val out = ArrayList<String>()
            val sb = StringBuilder()
            for (para in text.split("\n\n")) {
                if (sb.isNotEmpty() && sb.length + para.length > charsPerPage) {
                    out.add(sb.toString().trim())
                    sb.clear()
                }
                if (para.length > charsPerPage) {
                    var i = 0
                    while (i < para.length) {
                        val end = min(para.length, i + charsPerPage)
                        out.add(para.substring(i, end).trim())
                        i = end
                    }
                } else {
                    if (sb.isNotEmpty()) sb.append("\n\n")
                    sb.append(para)
                }
            }
            if (sb.isNotEmpty()) out.add(sb.toString().trim())
            return out
        }

        private fun safeRelPath(baseDir: String, rawHref: String): String {
            val noFrag = rawHref.substringBefore('#').substringBefore('?')
            val decoded = try {
                URLDecoder.decode(noFrag, "UTF-8")
            } catch (_: Exception) {
                noFrag
            }
            val joined = if (baseDir.isEmpty()) decoded else "$baseDir$decoded"
            val parts = ArrayList<String>()
            for (seg in joined.replace('\\', '/').split('/')) {
                when {
                    seg.isEmpty() || seg == "." -> Unit
                    seg == ".." -> if (parts.isNotEmpty()) parts.removeAt(parts.size - 1)
                    else -> parts.add(seg)
                }
            }
            return parts.joinToString("/")
        }

        private fun readZipText(zip: ZipFile, entry: ZipEntry, maxBytes: Long = 24L * 1024L * 1024L): String {
            if (".." in entry.name.split('/')) throw SecurityException("Unsafe ZIP path")
            val raw = zip.getInputStream(entry).use { it.readBytes() }
            if (raw.size > maxBytes) throw SaidException(R.string.too_large, "ZIP entry too large")
            return raw.toString(Charsets.UTF_8)
        }

        private fun parseAttr(tag: String, attrName: String): String? {
            return Regex("$attrName\\s*=\\s*[\"']([^\"']+)[\"']", RegexOption.IGNORE_CASE)
                .find(tag)?.groupValues?.get(1)
        }

        fun open(context: Context, uri: Uri, title: String): EpubOfflineDocument {
            val tmp = File(context.cacheDir, "epub_${System.nanoTime()}.epub")
            try {
                context.contentResolver.openInputStream(uri)?.use { input ->
                    FileOutputStream(tmp).use { output -> input.copyTo(output) }
                } ?: throw IllegalStateException(context.getString(R.string.cant_read))

                val pages = ArrayList<String>()
                var toc = ArrayList<TocEntry>()
                val headings = HashSet<String>()
                var resolvedTitle = title

                ZipFile(tmp).use { zip ->
                    val containerEntry = zip.getEntry("META-INF/container.xml")
                    val opfPath = if (containerEntry != null) {
                        val xml = readZipText(zip, containerEntry)
                        Regex("full-path\\s*=\\s*[\"']([^\"']+)[\"']").find(xml)?.groupValues?.get(1)
                    } else null

                    val chapterSpecs = ArrayList<Pair<String, ZipEntry>>()
                    var navPath: String? = null
                    var ncxPath: String? = null
                    var opfDir = ""

                    if (opfPath != null) {
                        val opfEntry = zip.getEntry(opfPath)
                        if (opfEntry != null) {
                            opfDir = opfPath.substringBeforeLast('/', "").let { if (it.isEmpty()) "" else "$it/" }
                            val opfXml = readZipText(zip, opfEntry)
                            val opfTitleMatch = Regex("(?is)<dc:title[^>]*>(.*?)</dc:title>").find(opfXml)
                            val opfTitle = opfTitleMatch?.groupValues?.get(1)
                                ?.replace(TAG_RE, "")?.let { decodeHtmlEntities(it) }?.trim()
                            if (!opfTitle.isNullOrBlank()) resolvedTitle = opfTitle

                            val idToPath = HashMap<String, String>()
                            var ncxId: String? = null
                            val spineMatch = Regex("(?is)<spine[^>]*toc\\s*=\\s*[\"']([^\"']+)[\"']").find(opfXml)
                            if (spineMatch != null) ncxId = spineMatch.groupValues[1]

                            for (m in Regex("(?is)<item\\s+[^>]*>").findAll(opfXml)) {
                                val tag = m.value
                                val id = parseAttr(tag, "id") ?: continue
                                val rawHref = parseAttr(tag, "href") ?: continue
                                val resolved = safeRelPath(opfDir, rawHref)
                                idToPath[id] = resolved
                                val props = parseAttr(tag, "properties") ?: ""
                                val media = parseAttr(tag, "media-type") ?: ""
                                if (navPath == null && Regex("\\bnav\\b").containsMatchIn(props)) {
                                    navPath = resolved
                                }
                                if (ncxPath == null && (media.equals("application/x-dtbncx+xml", true) || id == ncxId)) {
                                    ncxPath = resolved
                                }
                            }
                            for (m in Regex("(?is)<itemref\\s+[^>]*>").findAll(opfXml)) {
                                val idref = parseAttr(m.value, "idref") ?: continue
                                val resolved = idToPath[idref] ?: continue
                                val e = zip.getEntry(resolved) ?: zip.getEntry(rawRelFallback(resolved))
                                if (e != null) chapterSpecs.add(resolved to e)
                            }
                        }
                    }

                    if (chapterSpecs.isEmpty()) {
                        val all = zip.entries().toList().filter {
                            val n = it.name.lowercase()
                            !it.isDirectory && ".." !in it.name.split('/') &&
                                (n.endsWith(".xhtml") || n.endsWith(".html") || n.endsWith(".htm"))
                        }.sortedBy { it.name }
                        for (e in all) chapterSpecs.add(e.name to e)
                    }

                    val pathToStartPage = HashMap<String, Int>()
                    val fallbackToc = ArrayList<TocEntry>()
                    for ((cIdx, pair) in chapterSpecs.withIndex()) {
                        val (chapPath, entry) = pair
                        val html = readZipText(zip, entry)
                        val startPage = pages.size
                        pathToStartPage[chapPath.lowercase()] = startPage
                        pathToStartPage[chapPath.substringAfterLast('/').lowercase()] = startPage

                        for (hm in HEADING_EXTRACT_RE.findAll(html)) {
                            val hText = decodeHtmlEntities(hm.groupValues[1].replace(TAG_RE, "")).trim()
                            if (hText.isNotEmpty()) headings.add(hText)
                        }
                        val titleMatch = TITLE_RE.find(html)
                        val chTitle = decodeHtmlEntities(
                            (titleMatch?.groupValues?.get(1)?.ifBlank { titleMatch.groupValues[2] } ?: "")
                                .replace(TAG_RE, "")
                        ).trim().ifBlank { context.getString(R.string.chapter, cIdx + 1) }

                        val plain = stripHtml(html)
                        if (plain.isBlank()) continue
                        fallbackToc.add(TocEntry(chTitle, startPage, 0))
                        pages.addAll(paginateText(plain))
                    }

                    // Parse nav.xhtml or toc.ncx for real chapter hierarchy when present
                    if (navPath != null) {
                        val navEntry = zip.getEntry(navPath)
                        if (navEntry != null) {
                            val navHtml = readZipText(zip, navEntry)
                            val navDir = navPath.substringBeforeLast('/', "").let { if (it.isEmpty()) "" else "$it/" }
                            val navBlock = Regex("(?is)<nav[^>]*epub:type\\s*=\\s*[\"'][^\"']*\\btoc\\b[^\"']*[\"'][^>]*>(.*?)</nav>")
                                .find(navHtml)?.groupValues?.get(1) ?: navHtml
                            for (aMatch in Regex("(?is)<a\\s+[^>]*href\\s*=\\s*[\"']([^\"']+)[\"'][^>]*>(.*?)</a>").findAll(navBlock)) {
                                val target = safeRelPath(navDir, aMatch.groupValues[1])
                                val label = decodeHtmlEntities(aMatch.groupValues[2].replace(TAG_RE, "")).trim()
                                if (label.isEmpty()) continue
                                val pg = pathToStartPage[target.lowercase()]
                                    ?: pathToStartPage[target.substringAfterLast('/').lowercase()]
                                    ?: continue
                                toc.add(TocEntry(label, pg, 0))
                                headings.add(label)
                            }
                        }
                    }
                    if (toc.isEmpty() && ncxPath != null) {
                        val ncxEntry = zip.getEntry(ncxPath)
                        if (ncxEntry != null) {
                            val ncxXml = readZipText(zip, ncxEntry)
                            val ncxDir = ncxPath.substringBeforeLast('/', "").let { if (it.isEmpty()) "" else "$it/" }
                            val npRe = Regex("(?is)<navPoint\\b[^>]*>.*?<text[^>]*>(.*?)</text>.*?<content[^>]*src\\s*=\\s*[\"']([^\"']+)[\"']")
                            for (m in npRe.findAll(ncxXml)) {
                                val label = decodeHtmlEntities(m.groupValues[1].replace(TAG_RE, "")).trim()
                                val target = safeRelPath(ncxDir, m.groupValues[2])
                                if (label.isEmpty()) continue
                                val pg = pathToStartPage[target.lowercase()]
                                    ?: pathToStartPage[target.substringAfterLast('/').lowercase()]
                                    ?: continue
                                toc.add(TocEntry(label, pg, 0))
                                headings.add(label)
                            }
                        }
                    }
                    if (toc.isEmpty()) toc = fallbackToc
                }
                if (pages.isEmpty()) pages.add(context.getString(R.string.empty_document))
                return EpubOfflineDocument(resolvedTitle, pages, toc, headings)
            } finally {
                try { tmp.delete() } catch (_: Exception) {}
            }
        }

        private fun rawRelFallback(resolved: String): String = resolved.trimStart('/')
    }
}

/**
 * 100% Offline FictionBook 2 (.fb2 / .fb2.zip) e-book reader: XXE-safe XML parser extracting
 * book title, nested section TOC, paragraphs, epigraphs, poems, and clean paginated book typography.
 */
class Fb2OfflineDocument private constructor(
    override val title: String,
    private val pages: List<String>,
    private val toc: List<TocEntry>,
    private val headingTitles: Set<String>,
) : OfflineDocument {
    override val formatBadge: String = "FB2"
    override val pageCount: Int = pages.size

    override fun renderPage(index: Int, targetWidthPx: Int, cropMargins: Boolean, rotationDeg: Int): Bitmap? {
        if (index !in pages.indices) return null
        return renderBookPageBitmap(pages[index], index, pages.size, headingTitles, targetWidthPx, cropMargins, rotationDeg)
    }

    override fun extractPageText(index: Int): String = pages.getOrNull(index) ?: ""
    override fun getTableOfContents(): List<TocEntry> = toc

    override fun searchText(query: String, maxHits: Int): List<SearchHit> {
        val q = query.trim()
        if (q.isEmpty()) return emptyList()
        val hits = ArrayList<SearchHit>()
        for ((idx, content) in pages.withIndex()) {
            if (hits.size >= maxHits) break
            val pair = buildSnippet(content, q)
            if (pair != null) hits.add(SearchHit(idx, pair.first, pair.second))
        }
        return hits
    }

    override fun close() {}

    companion object {
        private val DOCTYPE_RE = Regex("(?is)<!DOCTYPE[^>]*?(?:\\[[^]]*\\][^>]*)?>")
        private val XML_ENC_RE = Regex("encoding\\s*=\\s*[\"']([^\"']+)[\"']", RegexOption.IGNORE_CASE)

        internal data class ParsedFb2(
            val bookTitle: String?,
            val pages: List<String>,
            val toc: List<TocEntry>,
            val headings: Set<String>,
        )

        internal fun parseFb2Xml(xml: String): Pair<List<String>, List<TocEntry>> {
            val res = parseFb2XmlDetailed(xml)
            return res.pages to res.toc
        }

        internal fun parseFb2XmlDetailed(xml: String): ParsedFb2 {
            val safeXml = DOCTYPE_RE.replace(xml, "")
            val factory = DocumentBuilderFactory.newInstance().apply {
                isNamespaceAware = false
                isXIncludeAware = false
                setExpandEntityReferences(false)
                for ((feat, state) in listOf(
                    "http://apache.org/xml/features/disallow-doctype-decl" to true,
                    "http://xml.org/sax/features/external-general-entities" to false,
                    "http://xml.org/sax/features/external-parameter-entities" to false,
                    "http://apache.org/xml/features/nonvalidating/load-external-dtd" to false,
                )) {
                    try { setFeature(feat, state) } catch (_: Exception) {}
                }
            }
            val doc = factory.newDocumentBuilder().parse(ByteArrayInputStream(safeXml.toByteArray(Charsets.UTF_8)))
            doc.documentElement?.normalize()

            var bookTitle: String? = null
            val titleNodes = doc.getElementsByTagName("book-title")
            if (titleNodes.length > 0) {
                bookTitle = titleNodes.item(0)?.textContent?.replace(Regex("\\s+"), " ")?.trim()
            }

            val allPages = ArrayList<String>()
            val toc = ArrayList<TocEntry>()
            val headings = HashSet<String>()

            fun nodeText(n: org.w3c.dom.Node): String = n.textContent.replace(Regex("\\s+"), " ").trim()

            fun flushParas(paras: MutableList<String>) {
                if (paras.isEmpty()) return
                val text = paras.joinToString("\n\n")
                allPages.addAll(EpubOfflineDocument.paginateText(text))
                paras.clear()
            }

            fun walkSection(el: org.w3c.dom.Element, depth: Int, paras: MutableList<String>) {
                val children = el.childNodes
                for (i in 0 until children.length) {
                    val ch = children.item(i) as? org.w3c.dom.Element ?: continue
                    val tag = ch.tagName.substringAfter(':').lowercase()
                    when (tag) {
                        "title" -> {
                            flushParas(paras)
                            val titleLine = nodeText(ch)
                            if (titleLine.isNotEmpty()) {
                                toc.add(TocEntry(titleLine, allPages.size, depth.coerceIn(0, 3)))
                                headings.add(titleLine)
                                paras.add(titleLine)
                            }
                        }
                        "subtitle" -> {
                            val sub = nodeText(ch)
                            if (sub.isNotEmpty()) {
                                headings.add(sub)
                                paras.add(sub)
                            }
                        }
                        "section" -> walkSection(ch, depth + 1, paras)
                        "poem" -> {
                            val lines = ArrayList<String>()
                            val stanzas = ch.getElementsByTagName("v")
                            for (j in 0 until stanzas.length) {
                                val line = nodeText(stanzas.item(j))
                                if (line.isNotEmpty()) lines.add(line)
                            }
                            if (lines.isNotEmpty()) paras.add(lines.joinToString("\n"))
                        }
                        "epigraph", "cite" -> {
                            val subParas = ch.getElementsByTagName("p")
                            for (j in 0 until subParas.length) {
                                val t = nodeText(subParas.item(j))
                                if (t.isNotEmpty()) paras.add(t)
                            }
                        }
                        "p" -> {
                            val t = nodeText(ch)
                            if (t.isNotEmpty()) paras.add(t)
                        }
                    }
                }
            }

            val bodies = doc.getElementsByTagName("body")
            val buffer = ArrayList<String>()
            for (i in 0 until bodies.length) {
                val bodyEl = bodies.item(i) as? org.w3c.dom.Element ?: continue
                walkSection(bodyEl, -1, buffer)
                flushParas(buffer)
            }
            return ParsedFb2(bookTitle?.ifBlank { null }, allPages, toc, headings)
        }

        private fun decodeFb2Bytes(raw: ByteArray): String {
            val head = raw.take(256).toByteArray().toString(Charsets.ISO_8859_1)
            val encName = XML_ENC_RE.find(head)?.groupValues?.get(1) ?: "UTF-8"
            val cs = try {
                java.nio.charset.Charset.forName(encName)
            } catch (_: Exception) {
                Charsets.UTF_8
            }
            return String(raw, cs)
        }

        fun open(context: Context, uri: Uri, title: String): Fb2OfflineDocument {
            val tmp = File(context.cacheDir, "fb2_${System.nanoTime()}.tmp")
            try {
                context.contentResolver.openInputStream(uri)?.use { input ->
                    FileOutputStream(tmp).use { output -> input.copyTo(output) }
                } ?: throw IllegalStateException(context.getString(R.string.cant_read))

                val rawBytes = tmp.readBytes()
                val xmlBytes = if (rawBytes.size >= 4 &&
                    rawBytes[0] == 0x50.toByte() && rawBytes[1] == 0x4B.toByte()
                ) {
                    ZipFile(tmp).use { zip ->
                        val entry = zip.entries().toList().firstOrNull {
                            !it.isDirectory && ".." !in it.name.split('/') &&
                                (it.name.lowercase().endsWith(".fb2") || it.name.lowercase().endsWith(".xml"))
                        } ?: throw IllegalStateException(context.getString(R.string.bad_file))
                        val b = zip.getInputStream(entry).use { it.readBytes() }
                        if (b.size > 32 * 1024 * 1024) throw SaidException(R.string.too_large, "FB2 entry too large")
                        b
                    }
                } else {
                    rawBytes
                }
                val parsed = parseFb2XmlDetailed(decodeFb2Bytes(xmlBytes))
                val pages = parsed.pages.ifEmpty { listOf(context.getString(R.string.empty_document)) }
                return Fb2OfflineDocument(parsed.bookTitle ?: title, pages, parsed.toc, parsed.headings)
            } finally {
                try { tmp.delete() } catch (_: Exception) {}
            }
        }
    }
}

/**
 * 100% Offline Microsoft Word (.docx) reader: parses word/document.xml paragraphs & headings
 * into crisp paginated pages with TOC, Full-Text Search, and Read Out Loud.
 */
class DocxOfflineDocument private constructor(
    override val title: String,
    private val pages: List<String>,
    private val toc: List<TocEntry>,
) : OfflineDocument {
    override val formatBadge: String = "DOCX"
    override val pageCount: Int = pages.size

    override fun renderPage(index: Int, targetWidthPx: Int, cropMargins: Boolean, rotationDeg: Int): Bitmap? {
        if (index !in pages.indices) return null
        val w = targetWidthPx.coerceIn(360, 2200)
        val h = (w * 1.414f).toInt()
        val bmp = Bitmap.createBitmap(w, h, Bitmap.Config.ARGB_8888)
        bmp.eraseColor(Color.WHITE)
        val canvas = Canvas(bmp)
        val pad = (w * 0.075f).toInt()
        val paint = TextPaint(Paint.ANTI_ALIAS_FLAG).apply {
            color = Color.parseColor("#111827")
            textSize = (w * 0.029f).coerceIn(14f, 46f)
        }
        val contentW = max(100, w - pad * 2)
        val layout = StaticLayout.Builder
            .obtain(pages[index], 0, pages[index].length, paint, contentW)
            .setAlignment(Layout.Alignment.ALIGN_NORMAL)
            .setLineSpacing(5f, 1.28f)
            .build()
        canvas.save()
        canvas.translate(pad.toFloat(), pad.toFloat())
        layout.draw(canvas)
        canvas.restore()

        val transformed = applyTransformations(bmp, cropMargins, rotationDeg)
        if (transformed !== bmp) bmp.recycle()
        return transformed
    }

    override fun extractPageText(index: Int): String = pages.getOrNull(index) ?: ""
    override fun getTableOfContents(): List<TocEntry> = toc

    override fun searchText(query: String, maxHits: Int): List<SearchHit> {
        val q = query.trim()
        if (q.isEmpty()) return emptyList()
        val hits = ArrayList<SearchHit>()
        for ((idx, content) in pages.withIndex()) {
            if (hits.size >= maxHits) break
            val pair = buildSnippet(content, q)
            if (pair != null) hits.add(SearchHit(idx, pair.first, pair.second))
        }
        return hits
    }

    override fun close() {}

    companion object {
        private val PARA_RE = Regex("(?is)<w:p[\\s>].*?</w:p>")
        private val TEXT_RE = Regex("(?is)<w:t[^>]*>(.*?)</w:t>")
        private val HEADING_RE = Regex("(?i)pStyle[^>]*w:val\\s*=\\s*\"Heading([1-4])\"")

        fun open(context: Context, uri: Uri, title: String): DocxOfflineDocument {
            val tmp = File(context.cacheDir, "docx_${System.nanoTime()}.docx")
            try {
                context.contentResolver.openInputStream(uri)?.use { input ->
                    FileOutputStream(tmp).use { output -> input.copyTo(output) }
                } ?: throw IllegalStateException(context.getString(R.string.cant_read))

                val pages = ArrayList<String>()
                val toc = ArrayList<TocEntry>()
                ZipFile(tmp).use { zip ->
                    val docEntry = zip.getEntry("word/document.xml")
                        ?: throw IllegalStateException(context.getString(R.string.bad_file))
                    val xml = zip.getInputStream(docEntry).bufferedReader(Charsets.UTF_8).use { it.readText() }
                    val sb = StringBuilder()
                    val charsPerPage = 1600
                    for (pm in PARA_RE.findAll(xml)) {
                        val pXml = pm.value
                        val text = TEXT_RE.findAll(pXml).joinToString("") { it.groupValues[1] }
                            .replace("&amp;", "&")
                            .replace("&lt;", "<")
                            .replace("&gt;", ">")
                            .replace("&quot;", "\"")
                            .replace("&apos;", "'")
                            .trim()
                        if (text.isEmpty()) continue
                        if (sb.isNotEmpty() && sb.length + text.length > charsPerPage) {
                            pages.add(sb.toString().trim())
                            sb.clear()
                        }
                        val hm = HEADING_RE.find(pXml)
                        if (hm != null) {
                            val lvl = (hm.groupValues[1].toIntOrNull() ?: 1) - 1
                            toc.add(TocEntry(text, pages.size, lvl.coerceIn(0, 3)))
                        }
                        if (sb.isNotEmpty()) sb.append("\n\n")
                        sb.append(text)
                    }
                    if (sb.isNotEmpty()) pages.add(sb.toString().trim())
                }
                if (pages.isEmpty()) pages.add(context.getString(R.string.empty_document))
                return DocxOfflineDocument(title, pages, toc)
            } finally {
                try { tmp.delete() } catch (_: Exception) {}
            }
        }
    }
}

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
import com.tom_roush.pdfbox.android.PDFBoxResourceLoader
import com.tom_roush.pdfbox.pdmodel.PDDocument
import com.tom_roush.pdfbox.pdmodel.encryption.InvalidPasswordException
import com.tom_roush.pdfbox.pdmodel.interactive.documentnavigation.outline.PDOutlineItem
import com.tom_roush.pdfbox.text.PDFTextStripper
import java.io.Closeable
import java.io.File
import java.io.FileOutputStream
import java.util.concurrent.atomic.AtomicBoolean
import java.util.zip.ZipEntry
import java.util.zip.ZipFile
import kotlin.math.max
import kotlin.math.min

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
    fun extractPageText(index: Int): String = ""
    fun getTableOfContents(): List<TocEntry> = emptyList()
    fun searchText(query: String, maxHits: Int = 80): List<SearchHit> = emptyList()
    fun copyPrintablePdfTo(out: java.io.OutputStream): Boolean = false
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
        val ext = displayName.substringAfterLast('.', "").lowercase()
        val mime = try {
            context.contentResolver.getType(uri)?.lowercase() ?: ""
        } catch (_: Exception) {
            ""
        }
        return when {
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
                } ?: throw IllegalStateException("Cannot read selected PDF")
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
                } ?: throw IllegalStateException("Cannot read selected CBZ archive")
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
                    throw IllegalStateException("CBZ archive contains no images")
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

/**
 * 100% Offline EPUB e-book reader: parses container.xml -> OPF spine -> XHTML chapters
 * into crisp paginated pages with real chapter Table of Contents, Full-Text Search, and Read Out Loud.
 */
class EpubOfflineDocument private constructor(
    override val title: String,
    private val pages: List<String>,
    private val toc: List<TocEntry>,
) : OfflineDocument {
    override val formatBadge: String = "EPUB"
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
            textSize = (w * 0.030f).coerceIn(15f, 48f)
        }
        val contentW = max(100, w - pad * 2)
        val layout = StaticLayout.Builder
            .obtain(pages[index], 0, pages[index].length, paint, contentW)
            .setAlignment(Layout.Alignment.ALIGN_NORMAL)
            .setLineSpacing(5f, 1.3f)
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
        private val TAG_RE = Regex("<[^>]+>")
        private val BLOCK_RE = Regex("(?i)</?(p|div|br|h[1-6]|li|tr|blockquote)[^>]*>")
        private val TITLE_RE = Regex("(?is)<h[1-3][^>]*>(.*?)</h[1-3]>|<title[^>]*>(.*?)</title>")

        internal fun stripHtml(html: String): String {
            var s = html.replace(Regex("(?is)<(script|style)[^>]*>.*?</\\1>"), " ")
            s = s.replace(BLOCK_RE, "\n")
            s = s.replace(TAG_RE, "")
            s = s.replace("&nbsp;", " ")
                .replace("&amp;", "&")
                .replace("&lt;", "<")
                .replace("&gt;", ">")
                .replace("&quot;", "\"")
                .replace("&#39;", "'")
                .replace("&apos;", "'")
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

        fun open(context: Context, uri: Uri, title: String): EpubOfflineDocument {
            val tmp = File(context.cacheDir, "epub_${System.nanoTime()}.epub")
            try {
                context.contentResolver.openInputStream(uri)?.use { input ->
                    FileOutputStream(tmp).use { output -> input.copyTo(output) }
                } ?: throw IllegalStateException("Cannot read EPUB file")

                val pages = ArrayList<String>()
                val toc = ArrayList<TocEntry>()
                ZipFile(tmp).use { zip ->
                    // 1. Find OPF path from META-INF/container.xml
                    val containerEntry = zip.getEntry("META-INF/container.xml")
                    val opfPath = if (containerEntry != null) {
                        val xml = zip.getInputStream(containerEntry).bufferedReader(Charsets.UTF_8).use { it.readText() }
                        Regex("full-path\\s*=\\s*\"([^\"]+)\"").find(xml)?.groupValues?.get(1)
                    } else null

                    val chapterEntries = ArrayList<ZipEntry>()
                    if (opfPath != null) {
                        val opfEntry = zip.getEntry(opfPath)
                        if (opfEntry != null) {
                            val opfDir = opfPath.substringBeforeLast('/', "").let { if (it.isEmpty()) "" else "$it/" }
                            val opfXml = zip.getInputStream(opfEntry).bufferedReader(Charsets.UTF_8).use { it.readText() }
                            val idToHref = HashMap<String, String>()
                            for (m in Regex("<item\\s+[^>]*>").findAll(opfXml)) {
                                val tag = m.value
                                val id = Regex("id\\s*=\\s*\"([^\"]+)\"").find(tag)?.groupValues?.get(1) ?: continue
                                val href = Regex("href\\s*=\\s*\"([^\"]+)\"").find(tag)?.groupValues?.get(1) ?: continue
                                idToHref[id] = href
                            }
                            for (m in Regex("<itemref\\s+[^>]*idref\\s*=\\s*\"([^\"]+)\"").findAll(opfXml)) {
                                val href = idToHref[m.groupValues[1]] ?: continue
                                val e = zip.getEntry("$opfDir$href") ?: zip.getEntry(href)
                                if (e != null) chapterEntries.add(e)
                            }
                        }
                    }
                    // Fallback: all .xhtml / .html files in archive order
                    if (chapterEntries.isEmpty()) {
                        val all = zip.entries().toList().filter {
                            val n = it.name.lowercase()
                            !it.isDirectory && (n.endsWith(".xhtml") || n.endsWith(".html") || n.endsWith(".htm"))
                        }.sortedBy { it.name }
                        chapterEntries.addAll(all)
                    }

                    for ((cIdx, entry) in chapterEntries.withIndex()) {
                        val html = zip.getInputStream(entry).bufferedReader(Charsets.UTF_8).use { it.readText() }
                        val titleMatch = TITLE_RE.find(html)
                        val chTitle = (titleMatch?.groupValues?.get(1)?.ifBlank { titleMatch.groupValues[2] } ?: "")
                            .replace(TAG_RE, "").trim().ifBlank { "Chapter ${cIdx + 1}" }
                        val plain = stripHtml(html)
                        if (plain.isBlank()) continue
                        toc.add(TocEntry(chTitle, pages.size, 0))
                        pages.addAll(paginateText(plain))
                    }
                }
                if (pages.isEmpty()) pages.add("(No readable chapters found in EPUB)")
                return EpubOfflineDocument(title, pages, toc)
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
                } ?: throw IllegalStateException("Cannot read DOCX file")

                val pages = ArrayList<String>()
                val toc = ArrayList<TocEntry>()
                ZipFile(tmp).use { zip ->
                    val docEntry = zip.getEntry("word/document.xml")
                        ?: throw IllegalStateException("Invalid DOCX (missing word/document.xml)")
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
                if (pages.isEmpty()) pages.add("(Empty Word document)")
                return DocxOfflineDocument(title, pages, toc)
            } finally {
                try { tmp.delete() } catch (_: Exception) {}
            }
        }
    }
}

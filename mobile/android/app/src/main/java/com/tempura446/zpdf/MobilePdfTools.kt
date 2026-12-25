// Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE.
package com.tempura446.zpdf

import android.content.Context
import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.ColorMatrix
import android.graphics.ColorMatrixColorFilter
import android.graphics.Paint
import android.graphics.pdf.PdfRenderer
import android.net.Uri
import android.os.ParcelFileDescriptor
import com.tom_roush.pdfbox.cos.COSName
import com.tom_roush.pdfbox.io.MemoryUsageSetting
import com.tom_roush.pdfbox.multipdf.PDFMergerUtility
import com.tom_roush.pdfbox.pdmodel.PDDocument
import com.tom_roush.pdfbox.pdmodel.PDPage
import com.tom_roush.pdfbox.pdmodel.PDPageContentStream
import com.tom_roush.pdfbox.pdmodel.common.PDRectangle
import com.tom_roush.pdfbox.pdmodel.encryption.AccessPermission
import com.tom_roush.pdfbox.pdmodel.encryption.StandardProtectionPolicy
import com.tom_roush.pdfbox.pdmodel.graphics.color.PDColor
import com.tom_roush.pdfbox.pdmodel.graphics.color.PDDeviceRGB
import com.tom_roush.pdfbox.pdmodel.graphics.image.JPEGFactory
import com.tom_roush.pdfbox.pdmodel.graphics.image.PDImageXObject
import com.tom_roush.pdfbox.pdmodel.graphics.state.PDExtendedGraphicsState
import com.tom_roush.pdfbox.pdmodel.interactive.annotation.PDAnnotationText
import com.tom_roush.pdfbox.pdmodel.interactive.form.PDCheckBox
import com.tom_roush.pdfbox.pdmodel.interactive.form.PDChoice
import com.tom_roush.pdfbox.pdmodel.interactive.form.PDRadioButton
import com.tom_roush.pdfbox.pdmodel.interactive.form.PDTextField
import com.tom_roush.pdfbox.util.Matrix
import java.io.File
import java.io.FileOutputStream
import kotlin.math.max
import kotlin.math.min

/**
 * Metadata for an interactive PDF AcroForm field.
 */
data class PdfFormFieldInfo(
    val fullyQualifiedName: String,
    val label: String,
    val fieldType: String, // "text", "checkbox", "choice", "radio"
    val value: String,
    val options: List<String> = emptyList(),
)

/**
 * Normalized [0..1] freehand stroke (pen, signature, or translucent highlighter)
 * anchored to a specific PDF page.
 */
data class InkStroke(
    val points: List<Pair<Float, Float>>, // (xNorm 0..1, yNorm 0..1 from top-left)
    val colorInt: Int,
    val widthNorm: Float, // stroke width as fraction of page width
    val isHighlighter: Boolean = false,
)

/**
 * Normalized [0..1] typed text / date / initials stamp for offline Fill & Sign.
 */
data class TextStamp(
    val xNorm: Float,
    val yNorm: Float,
    val text: String,
    val colorInt: Int,
    val fontSizeNorm: Float = 0.024f,
)

/**
 * Normalized [0..1] PDF sticky note comment (saved as standard PDF PDAnnotationText).
 */
data class StickyNote(
    val xNorm: Float,
    val yNorm: Float,
    val text: String,
)

/**
 * Normalized [0..1] permanent black-box redaction region.
 */
data class RedactionBox(
    val leftNorm: Float,
    val topNorm: Float,
    val rightNorm: Float,
    val bottomNorm: Float,
)

/**
 * Page organization operation (reorder, rotate, delete by omission).
 */
data class PageOrganizeOp(
    val sourcePageIndex: Int,
    val extraRotationDeg: Int = 0,
)

/**
 * 100% Offline Mobile PDF Power Tools powered by PDFBox-Android:
 * - Permanent vector Ink / Highlighter / Signature + Fill & Sign Text Stamps
 * - Offline Page Organizer (Reorder, Rotate, Delete pages)
 * - Multi-PDF Merge & Page Split / Extraction
 * - Camera / Gallery Photos -> Multi-Page Scanned PDF with document contrast boost
 */
object MobilePdfTools {

    /**
     * Permanently burn freehand ink / highlighter / signature strokes, typed text stamps,
     * real PDF Sticky Notes (`PDAnnotationText`), and permanent black-box redactions into a PDF copy.
     */
    fun burnInkAnnotations(
        context: Context,
        srcUri: Uri,
        destUri: Uri,
        strokesByPage: Map<Int, List<InkStroke>>,
        password: String? = null,
        textStampsByPage: Map<Int, List<TextStamp>> = emptyMap(),
        stickyNotesByPage: Map<Int, List<StickyNote>> = emptyMap(),
        redactionsByPage: Map<Int, List<RedactionBox>> = emptyMap(),
    ): Int {
        DocumentOpener.ensurePdfBox(context)
        val tmpIn = copyToTemp(context, srcUri, "ann_in", ".pdf")
        val tmpMid = File(context.cacheDir, "ann_mid_${System.nanoTime()}.pdf")
        val tmpOut = File(context.cacheDir, "ann_out_${System.nanoTime()}.pdf")
        var totalDrawn = 0
        val redacted = redactionsByPage.filterValues { it.isNotEmpty() }
        var protection: PdfProtection? = null
        try {
            val doc = if (!password.isNullOrEmpty()) PDDocument.load(tmpIn, password) else PDDocument.load(tmpIn)
            doc.use { pd ->
                protection = PdfProtection.of(pd, tmpIn, password)
                if (pd.isEncrypted) pd.isAllSecurityToBeRemoved = true
                val allPages = (strokesByPage.keys + textStampsByPage.keys + stickyNotesByPage.keys).sorted()
                for (pageIdx in allPages) {
                    if (pageIdx !in 0 until pd.numberOfPages) continue
                    val strokes = strokesByPage[pageIdx].orEmpty()
                    val stamps = textStampsByPage[pageIdx].orEmpty()
                    // (a note on a page that becomes a picture is added after that)
                    val notes = if (pageIdx in redacted) emptyList() else stickyNotesByPage[pageIdx].orEmpty()
                    if (strokes.isEmpty() && stamps.isEmpty() && notes.isEmpty()) continue
                    val page = pd.getPage(pageIdx)
                    val box = page.cropBox ?: page.mediaBox
                    val pw = box.width
                    val ph = box.height
                    val ox = box.lowerLeftX
                    val oy = box.lowerLeftY
                    val rot = ((page.rotation % 360) + 360) % 360
                    val dispW = if (rot == 90 || rot == 270) ph else pw

                    fun mapX(xNorm: Float, yNorm: Float): Float = when (rot) {
                        90 -> ox + yNorm * pw
                        180 -> ox + (1f - xNorm) * pw
                        270 -> ox + (1f - yNorm) * pw
                        else -> ox + xNorm * pw
                    }
                    fun mapY(xNorm: Float, yNorm: Float): Float = when (rot) {
                        90 -> oy + xNorm * ph
                        180 -> oy + yNorm * ph
                        270 -> oy + (1f - xNorm) * ph
                        else -> oy + (1f - yNorm) * ph
                    }

                    if (strokes.isNotEmpty() || stamps.isNotEmpty()) {
                        PDPageContentStream(
                            pd,
                            page,
                            PDPageContentStream.AppendMode.APPEND,
                            true,
                            true
                        ).use { cs ->
                            for (stroke in strokes) {
                                if (stroke.points.size < 2) continue
                                cs.saveGraphicsState()
                                if (stroke.isHighlighter) {
                                    val gs = PDExtendedGraphicsState().apply {
                                        nonStrokingAlphaConstant = 0.36f
                                        strokingAlphaConstant = 0.36f
                                    }
                                    cs.setGraphicsStateParameters(gs)
                                }
                                cs.setStrokingColor(
                                    Color.red(stroke.colorInt),
                                    Color.green(stroke.colorInt),
                                    Color.blue(stroke.colorInt)
                                )
                                cs.setLineCapStyle(1)
                                cs.setLineJoinStyle(1)
                                cs.setLineWidth((stroke.widthNorm * dispW).coerceIn(0.8f, 36f))

                                val first = stroke.points[0]
                                cs.moveTo(mapX(first.first, first.second), mapY(first.first, first.second))
                                for (i in 1 until stroke.points.size) {
                                    val pt = stroke.points[i]
                                    cs.lineTo(mapX(pt.first, pt.second), mapY(pt.first, pt.second))
                                }
                                cs.stroke()
                                cs.restoreGraphicsState()
                                totalDrawn++
                            }

                            for (stamp in stamps) {
                                val typed = PdfLabel.typed(stamp.text)
                                if (typed.isEmpty()) continue
                                val fontSize = (stamp.fontSizeNorm * dispW).coerceIn(8f, 48f)
                                val at = Matrix.getRotateInstance(
                                    Math.toRadians(rot.toDouble()),
                                    mapX(stamp.xNorm, stamp.yNorm),
                                    mapY(stamp.xNorm, stamp.yNorm),
                                )
                                PdfLabel(pd, typed).draw(cs, at, fontSize, stamp.colorInt)
                                totalDrawn++
                            }
                        }
                    }

                    for (note in notes) {
                        addNote(page, mapX(note.xNorm, note.yNorm), mapY(note.xNorm, note.yNorm), note.text)
                        totalDrawn++
                    }
                }
                if (redacted.isEmpty()) protection?.applyTo(pd)
                pd.save(if (redacted.isEmpty()) tmpOut else tmpMid)
            }

            if (redacted.isNotEmpty()) {
                val notes = stickyNotesByPage.filterKeys { it in redacted }
                totalDrawn += flattenRedactedPages(tmpMid, tmpOut, redacted, notes, protection)
                totalDrawn += notes.values.sumOf { it.size }
            }
            copyFileToUri(context, tmpOut, destUri)
        } finally {
            try { tmpIn.delete() } catch (_: Exception) {}
            try { tmpMid.delete() } catch (_: Exception) {}
            try { tmpOut.delete() } catch (_: Exception) {}
        }
        return totalDrawn
    }

    private fun addNote(page: PDPage, x: Float, y: Float, text: String) {
        val note = PDAnnotationText().apply {
            name = PDAnnotationText.NAME_COMMENT
            titlePopup = "ZPDF Note"
            contents = text
            color = PDColor(floatArrayOf(0.98f, 0.80f, 0.08f), PDDeviceRGB.INSTANCE)
            rectangle = PDRectangle(x - 10f, y - 10f, 20f, 20f)
        }
        page.annotations.add(note)
    }

    /** One page as a picture, and its size on paper in points. */
    internal class PagePicture(val bitmap: Bitmap, val widthPt: Float, val heightPt: Float)

    /**
     * Permanently destroy underlying text/graphics on pages with [RedactionBox] regions
     * by rasterizing those pages at crisp 2.5x resolution, burning solid opaque #000000 boxes
     * into the pixels, and replacing only the redacted pages while preserving all other pages.
     */
    private fun flattenRedactedPages(
        srcFile: File,
        outFile: File,
        redactionsByPage: Map<Int, List<RedactionBox>>,
        notesByPage: Map<Int, List<StickyNote>>,
        protection: PdfProtection?,
    ): Int {
        var pfd: ParcelFileDescriptor? = null
        var renderer: PdfRenderer? = null
        try {
            pfd = ParcelFileDescriptor.open(srcFile, ParcelFileDescriptor.MODE_READ_ONLY)
            renderer = PdfRenderer(pfd)
            val pages = renderer
            return replaceRedactedPages(srcFile, outFile, redactionsByPage, notesByPage, protection) { i ->
                pages.openPage(i).use { page ->
                    val ptW = page.width.toFloat().coerceAtLeast(72f)
                    val ptH = page.height.toFloat().coerceAtLeast(72f)
                    val scale = (2200f / max(ptW, ptH)).coerceIn(0.1f, 2.5f)
                    val bmp = Bitmap.createBitmap(
                        (ptW * scale).toInt().coerceAtLeast(100),
                        (ptH * scale).toInt().coerceAtLeast(100),
                        Bitmap.Config.ARGB_8888,
                    )
                    Canvas(bmp).drawColor(Color.WHITE)
                    page.render(bmp, null, null, PdfRenderer.Page.RENDER_MODE_FOR_DISPLAY)
                    PagePicture(bmp, ptW, ptH)
                }
            }
        } finally {
            try { renderer?.close() } catch (_: Exception) {}
            try { pfd?.close() } catch (_: Exception) {}
        }
    }

    /**
     * Strip hidden document and page metadata (/Info, XMP /Metadata, /PieceInfo,
     * /Names) from a redacted PDF so no redacted strings survive in hidden containers.
     */
    internal fun scrubHiddenData(doc: PDDocument) {
        try {
            val info = doc.documentInformation
            info.title = null
            info.author = null
            info.subject = null
            info.keywords = null
            info.creator = null
            info.producer = null
            doc.document.trailer.removeItem(COSName.INFO)
        } catch (_: Exception) {}
        try {
            val cat = doc.documentCatalog.cosObject
            cat.removeItem(COSName.METADATA)
            cat.removeItem(COSName.getPDFName("PieceInfo"))
            cat.removeItem(COSName.NAMES)
            cat.removeItem(COSName.OUTLINES)
        } catch (_: Exception) {}
        for (i in 0 until doc.numberOfPages) {
            try {
                val pdict = doc.getPage(i).cosObject
                pdict.removeItem(COSName.METADATA)
                pdict.removeItem(COSName.getPDFName("PieceInfo"))
            } catch (_: Exception) {}
        }
    }

    /**
     * Write [srcFile] to [outFile] with every page in [redactionsByPage] replaced by its
     * [picture] with the boxes on it. Nothing of those pages stays in the file.
     * When [cleanHidden] is true (default), hidden document/page metadata is also scrubbed.
     */
    internal fun replaceRedactedPages(
        srcFile: File,
        outFile: File,
        redactionsByPage: Map<Int, List<RedactionBox>>,
        notesByPage: Map<Int, List<StickyNote>>,
        protection: PdfProtection?,
        cleanHidden: Boolean = true,
        picture: (Int) -> PagePicture,
    ): Int {
        var boxCount = 0
        val black = Paint().apply {
            color = Color.BLACK
            style = Paint.Style.FILL
        }
        PDDocument.load(srcFile).use { srcDoc ->
            PDDocument().use { dstDoc ->
                val copy = PdfPageCopy(srcDoc, dstDoc)
                for (i in 0 until srcDoc.numberOfPages) {
                    val boxes = redactionsByPage[i].orEmpty()
                    if (boxes.isEmpty()) {
                        copy.add(i)
                        continue
                    }
                    val shown = picture(i)
                    val image = try {
                        val c = Canvas(shown.bitmap)
                        val w = shown.bitmap.width
                        val h = shown.bitmap.height
                        for (rb in boxes) {
                            c.drawRect(rb.leftNorm * w, rb.topNorm * h, rb.rightNorm * w, rb.bottomNorm * h, black)
                            boxCount++
                        }
                        JPEGFactory.createFromImage(dstDoc, shown.bitmap, 0.92f)
                    } finally {
                        if (!shown.bitmap.isRecycled) shown.bitmap.recycle()
                    }
                    val page = PDPage(PDRectangle(shown.widthPt, shown.heightPt))
                    dstDoc.addPage(page)
                    PDPageContentStream(dstDoc, page).use { cs ->
                        cs.drawImage(image, 0f, 0f, shown.widthPt, shown.heightPt)
                    }
                    for (note in notesByPage[i].orEmpty()) {
                        addNote(page, note.xNorm * shown.widthPt, (1f - note.yNorm) * shown.heightPt, note.text)
                    }
                    copy.replace(i, page)
                }
                copy.finish()
                if (cleanHidden) scrubHiddenData(dstDoc)
                protection?.applyTo(dstDoc)
                dstDoc.save(outFile)
            }
        }
        return boxCount
    }

    /**
     * Reorder, rotate, and delete pages 100% offline into a new PDF.
     */
    fun organizePages(
        context: Context,
        srcUri: Uri,
        destUri: Uri,
        ops: List<PageOrganizeOp>,
        password: String? = null,
    ): Int {
        require(ops.isNotEmpty()) { context.getString(R.string.keep_one) }
        DocumentOpener.ensurePdfBox(context)
        val tmpIn = copyToTemp(context, srcUri, "org_in", ".pdf")
        val tmpOut = File(context.cacheDir, "org_out_${System.nanoTime()}.pdf")
        try {
            val src = if (!password.isNullOrEmpty()) PDDocument.load(tmpIn, password) else PDDocument.load(tmpIn)
            src.use { pd ->
                val protection = PdfProtection.of(pd, tmpIn, password)
                PDDocument().use { dst ->
                    val copy = PdfPageCopy(pd, dst)
                    for (op in ops) {
                        if (op.sourcePageIndex !in 0 until pd.numberOfPages) continue
                        val imported = copy.add(op.sourcePageIndex)
                        if (op.extraRotationDeg % 360 != 0) {
                            imported.rotation = (imported.rotation + op.extraRotationDeg) % 360
                        }
                    }
                    require(dst.numberOfPages > 0) { context.getString(R.string.no_pages) }
                    copy.finish()
                    protection?.applyTo(dst)
                    dst.save(tmpOut)
                }
            }
            copyFileToUri(context, tmpOut, destUri)
            return ops.size
        } finally {
            try { tmpIn.delete() } catch (_: Exception) {}
            try { tmpOut.delete() } catch (_: Exception) {}
        }
    }

    /**
     * Merge 2 or more PDFs 100% offline.
     */
    fun mergePdfs(context: Context, srcUris: List<Uri>, destUri: Uri): Int {
        require(srcUris.size >= 2) { context.getString(R.string.merge_two) }
        DocumentOpener.ensurePdfBox(context)
        val tempInputs = ArrayList<File>()
        val tmpOut = File(context.cacheDir, "merged_${System.nanoTime()}.pdf")
        try {
            val merger = PDFMergerUtility().apply {
                destinationFileName = tmpOut.absolutePath
            }
            for ((idx, uri) in srcUris.withIndex()) {
                val f = copyToTemp(context, uri, "merge_$idx", ".pdf")
                tempInputs.add(f)
                merger.addSource(f)
            }
            merger.mergeDocuments(MemoryUsageSetting.setupMixed(32L * 1024L * 1024L))
            copyFileToUri(context, tmpOut, destUri)
            return srcUris.size
        } finally {
            for (f in tempInputs) {
                try { f.delete() } catch (_: Exception) {}
            }
            try { tmpOut.delete() } catch (_: Exception) {}
        }
    }

    /**
     * Parse a 1-indexed page specification like "1-3, 5, 7-9" into sorted 0-indexed page numbers.
     */
    fun parsePageSpec(spec: String, totalPages: Int): List<Int> {
        if (totalPages <= 0) return emptyList()
        val out = LinkedHashSet<Int>()
        for (rawPart in spec.split(",", ";")) {
            val part = rawPart.trim()
            if (part.isEmpty()) continue
            if (part.contains("-")) {
                val pieces = part.split("-", limit = 2)
                val a = pieces[0].trim().toIntOrNull() ?: continue
                val b = pieces[1].trim().toIntOrNull() ?: continue
                val lo = min(a, b).coerceIn(1, totalPages)
                val hi = max(a, b).coerceIn(1, totalPages)
                for (p in lo..hi) out.add(p - 1)
            } else {
                val p = part.toIntOrNull() ?: continue
                if (p in 1..totalPages) out.add(p - 1)
            }
        }
        return out.toList()
    }

    /**
     * Extract selected pages (e.g. "1-3, 5") from a PDF 100% offline into a new PDF.
     */
    fun extractPages(context: Context, srcUri: Uri, pageSpec: String, destUri: Uri): Int {
        DocumentOpener.ensurePdfBox(context)
        val tmpIn = copyToTemp(context, srcUri, "split_in", ".pdf")
        val tmpOut = File(context.cacheDir, "split_out_${System.nanoTime()}.pdf")
        try {
            PDDocument.load(tmpIn).use { src ->
                val indices = parsePageSpec(pageSpec, src.numberOfPages)
                require(indices.isNotEmpty()) { context.getString(R.string.pages_wrong, pageSpec, src.numberOfPages) }
                val protection = PdfProtection.of(src, tmpIn, null)
                PDDocument().use { dst ->
                    val copy = PdfPageCopy(src, dst)
                    for (idx in indices) copy.add(idx)
                    copy.finish()
                    protection?.applyTo(dst)
                    dst.save(tmpOut)
                }
                copyFileToUri(context, tmpOut, destUri)
                return indices.size
            }
        } finally {
            try { tmpIn.delete() } catch (_: Exception) {}
            try { tmpOut.delete() } catch (_: Exception) {}
        }
    }

    /**
     * Convert one or more camera/gallery images into a crisp multi-page PDF 100% offline.
     */
    fun imagesToPdf(
        context: Context,
        imageUris: List<Uri>,
        destUri: Uri,
        enhanceScan: Boolean = true,
    ): Int {
        require(imageUris.isNotEmpty()) { context.getString(R.string.no_pictures) }
        DocumentOpener.ensurePdfBox(context)
        val tmpOut = File(context.cacheDir, "scan_${System.nanoTime()}.pdf")
        var pagesAdded = 0
        try {
            PDDocument().use { doc ->
                for (uri in imageUris) {
                    val rawBmp = decodeDownsampled(context, uri, maxDim = 2000) ?: continue
                    val finalBmp = if (enhanceScan) enhanceDocumentScan(rawBmp) else rawBmp
                    if (finalBmp !== rawBmp) rawBmp.recycle()

                    val isLandscape = finalBmp.width > finalBmp.height
                    val pageRect = if (isLandscape) {
                        PDRectangle(PDRectangle.LETTER.height, PDRectangle.LETTER.width)
                    } else {
                        PDRectangle.LETTER
                    }
                    val page = PDPage(pageRect)
                    doc.addPage(page)

                    val pdImg = JPEGFactory.createFromImage(doc, finalBmp, 0.86f)
                    val margin = 18f
                    val availW = pageRect.width - margin * 2f
                    val availH = pageRect.height - margin * 2f
                    val scale = min(availW / finalBmp.width.toFloat(), availH / finalBmp.height.toFloat())
                    val drawW = finalBmp.width * scale
                    val drawH = finalBmp.height * scale
                    val dx = (pageRect.width - drawW) / 2f
                    val dy = (pageRect.height - drawH) / 2f

                    PDPageContentStream(doc, page).use { cs ->
                        cs.drawImage(pdImg, dx, dy, drawW, drawH)
                    }
                    finalBmp.recycle()
                    pagesAdded++
                }
                require(pagesAdded > 0) { context.getString(R.string.no_pictures) }
                doc.save(tmpOut)
            }
            copyFileToUri(context, tmpOut, destUri)
            return pagesAdded
        } finally {
            try { tmpOut.delete() } catch (_: Exception) {}
        }
    }

    private fun decodeDownsampled(context: Context, uri: Uri, maxDim: Int): Bitmap? {
        val opts = BitmapFactory.Options().apply { inJustDecodeBounds = true }
        if (uri.scheme == "file" && !uri.path.isNullOrEmpty()) {
            BitmapFactory.decodeFile(uri.path, opts)
        } else {
            val boundsStream = context.contentResolver.openInputStream(uri) ?: return null
            // Note: decodeStream with inJustDecodeBounds=true ALWAYS returns null by Android spec;
            // never chain `?.use { decodeStream(...) } ?: return null` here.
            boundsStream.use { BitmapFactory.decodeStream(it, null, opts) }
        }
        if (opts.outWidth <= 0 || opts.outHeight <= 0) return null
        var sample = 1
        while (max(opts.outWidth, opts.outHeight) / (sample * 2) >= maxDim) sample *= 2
        val decOpts = BitmapFactory.Options().apply { inSampleSize = sample }
        val raw = if (uri.scheme == "file" && !uri.path.isNullOrEmpty()) {
            BitmapFactory.decodeFile(uri.path, decOpts)
        } else {
            context.contentResolver.openInputStream(uri)?.use {
                BitmapFactory.decodeStream(it, null, decOpts)
            }
        } ?: return null

        val exifDeg = try {
            val exif = if (uri.scheme == "file" && !uri.path.isNullOrEmpty()) {
                android.media.ExifInterface(uri.path!!)
            } else {
                context.contentResolver.openInputStream(uri)?.use { android.media.ExifInterface(it) }
            }
            when (exif?.getAttributeInt(android.media.ExifInterface.TAG_ORIENTATION, android.media.ExifInterface.ORIENTATION_NORMAL)) {
                android.media.ExifInterface.ORIENTATION_ROTATE_90 -> 90f
                android.media.ExifInterface.ORIENTATION_ROTATE_180 -> 180f
                android.media.ExifInterface.ORIENTATION_ROTATE_270 -> 270f
                else -> 0f
            }
        } catch (_: Exception) {
            0f
        }
        if (exifDeg == 0f) return raw
        val m = android.graphics.Matrix().apply { postRotate(exifDeg) }
        val rotated = Bitmap.createBitmap(raw, 0, 0, raw.width, raw.height, m, true)
        if (rotated !== raw) raw.recycle()
        return rotated
    }

    /**
     * Gentle document scan contrast & brightness boost so paper looks crisp and clean.
     */
    private fun enhanceDocumentScan(src: Bitmap): Bitmap {
        val out = Bitmap.createBitmap(src.width, src.height, Bitmap.Config.ARGB_8888)
        val canvas = Canvas(out)
        val contrast = 1.22f
        val shift = (-0.5f * contrast + 0.5f) * 255f + 12f
        val cm = ColorMatrix(
            floatArrayOf(
                contrast, 0f, 0f, 0f, shift,
                0f, contrast, 0f, 0f, shift,
                0f, 0f, contrast, 0f, shift,
                0f, 0f, 0f, 1f, 0f
            )
        )
        val paint = Paint(Paint.ANTI_ALIAS_FLAG).apply { colorFilter = ColorMatrixColorFilter(cm) }
        canvas.drawBitmap(src, 0f, 0f, paint)
        return out
    }

    /** What is chosen in a dropdown or list (the first, of several): PDFBox's valueAsString is "[Red]". */
    private fun choiceValue(field: PDChoice): String = field.value.firstOrNull() ?: ""

    /**
     * Inspect interactive AcroForm fields in a PDF 100% offline.
     */
    fun inspectFormFields(context: Context, srcUri: Uri, password: String? = null): List<PdfFormFieldInfo> {
        DocumentOpener.ensurePdfBox(context)
        val tmpIn = copyToTemp(context, srcUri, "form_in", ".pdf")
        try {
            val doc = if (!password.isNullOrEmpty()) PDDocument.load(tmpIn, password) else PDDocument.load(tmpIn)
            doc.use { pd ->
                val form = pd.documentCatalog?.acroForm ?: return emptyList()
                val out = ArrayList<PdfFormFieldInfo>()
                for (field in form.fieldTree) {
                    val fqn = field.fullyQualifiedName ?: continue
                    val label = field.alternateFieldName?.takeIf { it.isNotBlank() } ?: fqn
                    when (field) {
                        is PDTextField -> out.add(
                            PdfFormFieldInfo(
                                fqn,
                                label,
                                if (field.isMultiline) "multiline" else "text",
                                field.valueAsString ?: "",
                            )
                        )
                        is PDCheckBox -> out.add(
                            PdfFormFieldInfo(fqn, label, "checkbox", if (field.isChecked) "true" else "false")
                        )
                        is PDRadioButton -> out.add(
                            PdfFormFieldInfo(
                                fqn,
                                label,
                                "radio",
                                field.valueAsString ?: "",
                                field.onValues?.toList() ?: emptyList(),
                            )
                        )
                        is PDChoice -> out.add(
                            PdfFormFieldInfo(
                                fqn,
                                label,
                                "choice",
                                choiceValue(field),
                                field.options ?: emptyList(),
                            )
                        )
                    }
                }
                return out
            }
        } finally {
            try { tmpIn.delete() } catch (_: Exception) {}
        }
    }

    /**
     * Switch a text field's Default Appearance (/DA) to auto-fit (`0 Tf`) when
     * the filled value would overflow its widget box at the existing fixed font
     * size, matching desktop ZPDF's auto-fit behavior so long text never clips.
     */
    private fun applyAutoFitDefaultAppearance(field: PDTextField, value: String) {
        if (value.isEmpty()) return
        try {
            val da = field.defaultAppearance?.trim().orEmpty()
            if (da.isEmpty()) {
                field.defaultAppearance = "/Helv 0 Tf 0 g"
                return
            }
            val tfRegex = Regex("""(/\S+)\s+([0-9]+(?:\.[0-9]+)?)\s+Tf""")
            val match = tfRegex.find(da) ?: return
            val fontSize = match.groupValues[2].toFloatOrNull() ?: return
            if (fontSize <= 0f) return // already auto-fit
            val rect = field.widgets?.firstOrNull()?.rectangle ?: return
            val boxW = (rect.width - 4f).coerceAtLeast(8f)
            val boxH = (rect.height - 4f).coerceAtLeast(8f)
            val overflows = if (field.isMultiline) {
                val charsPerLine = (boxW / (fontSize * 0.56f)).coerceAtLeast(1f)
                val estLines = value.split('\n').sumOf { line ->
                    max(1, kotlin.math.ceil(line.length / charsPerLine.toDouble()).toInt())
                }
                estLines * fontSize * 1.2f > boxH
            } else {
                value.length * fontSize * 0.56f > boxW
            }
            if (overflows) {
                val fontName = match.groupValues[1]
                field.defaultAppearance = da.replaceRange(match.range, "$fontName 0 Tf")
            }
        } catch (_: Exception) {
            // Keep original /DA if field metadata is non-standard
        }
    }

    /**
     * Fill interactive PDF AcroForm fields 100% offline, with optional flattening.
     */
    fun fillFormFields(
        context: Context,
        srcUri: Uri,
        destUri: Uri,
        values: Map<String, String>,
        flatten: Boolean = false,
        password: String? = null,
    ): Int {
        DocumentOpener.ensurePdfBox(context)
        val tmpIn = copyToTemp(context, srcUri, "form_fill_in", ".pdf")
        val tmpOut = File(context.cacheDir, "form_fill_out_${System.nanoTime()}.pdf")
        var updated = 0
        try {
            val doc = if (!password.isNullOrEmpty()) PDDocument.load(tmpIn, password) else PDDocument.load(tmpIn)
            doc.use { pd ->
                val protection = PdfProtection.of(pd, tmpIn, password)
                val form = pd.documentCatalog?.acroForm ?: throw IllegalStateException(context.getString(R.string.no_fields))
                for ((fqn, v) in values) {
                    val field = form.getField(fqn) ?: continue
                    try {
                        when (field) {
                            is PDCheckBox -> {
                                if (v == "true" || v == "1" || v.equals("yes", ignoreCase = true)) field.check()
                                else field.unCheck()
                                updated++
                            }
                            is PDRadioButton -> {
                                if (v.isNotBlank()) {
                                    field.setValue(v)
                                    updated++
                                }
                            }
                            is PDChoice -> {
                                // Left alone when it wasn't changed: a list can have
                                // more than one choice, and only the first is shown.
                                if (v != choiceValue(field)) {
                                    field.setValue(v)
                                    updated++
                                } else if (v.isNotBlank()) {
                                    updated++
                                }
                            }
                            is PDTextField -> {
                                applyAutoFitDefaultAppearance(field, v)
                                field.setValue(v)
                                updated++
                            }
                        }
                    } catch (_: Exception) {
                        // Skip invalid field value while preserving others
                    }
                }
                if (flatten) {
                    try { form.flatten() } catch (_: Exception) {}
                }
                protection?.applyTo(pd)
                pd.save(tmpOut)
            }
            copyFileToUri(context, tmpOut, destUri)
            return updated
        } finally {
            try { tmpIn.delete() } catch (_: Exception) {}
            try { tmpOut.delete() } catch (_: Exception) {}
        }
    }

    /**
     * 100% Offline PDF Compression: downsamples & JPEG-re-encodes oversized embedded images.
     * Returns Pair(originalBytes, compressedBytes).
     */
    fun compressPdf(
        context: Context,
        srcUri: Uri,
        destUri: Uri,
        jpegQuality: Float = 0.62f,
        maxImageDim: Int = 1400,
        password: String? = null,
    ): Pair<Long, Long> {
        DocumentOpener.ensurePdfBox(context)
        val tmpIn = copyToTemp(context, srcUri, "cmp_in", ".pdf")
        val tmpOut = File(context.cacheDir, "cmp_out_${System.nanoTime()}.pdf")
        try {
            val origBytes = tmpIn.length()
            val doc = if (!password.isNullOrEmpty()) PDDocument.load(tmpIn, password) else PDDocument.load(tmpIn)
            doc.use { pd ->
                val protection = PdfProtection.of(pd, tmpIn, password)
                for (page in pd.pages) {
                    val res = page.resources ?: continue
                    val names = res.xObjectNames?.toList() ?: continue
                    for (name in names) {
                        val xobj = try { res.getXObject(name) } catch (_: Exception) { null }
                        if (xobj is PDImageXObject && xobj.width > 128 && xobj.height > 128 &&
                            !xobj.isStencil && xobj.softMask == null && xobj.mask == null
                        ) {
                            val bmp = try { xobj.image } catch (_: Exception) { null } ?: continue
                            var scaled: Bitmap? = null
                            try {
                                scaled = if (max(bmp.width, bmp.height) > maxImageDim) {
                                    val ratio = maxImageDim.toFloat() / max(bmp.width, bmp.height).toFloat()
                                    Bitmap.createScaledBitmap(
                                        bmp,
                                        max(1, (bmp.width * ratio).toInt()),
                                        max(1, (bmp.height * ratio).toInt()),
                                        true
                                    )
                                } else bmp
                                val replacement = JPEGFactory.createFromImage(pd, scaled, jpegQuality)
                                val origLen = xobj.cosObject.length
                                val newLen = replacement.cosObject.length
                                if (origLen <= 0L || newLen < origLen) {
                                    res.put(name, replacement)
                                }
                            } catch (_: Exception) {
                            } finally {
                                if (scaled != null && scaled !== bmp && !scaled.isRecycled) scaled.recycle()
                                if (!bmp.isRecycled) bmp.recycle()
                            }
                        }
                    }
                }
                protection?.applyTo(pd)
                pd.save(tmpOut)
            }
            val newBytes = tmpOut.length()
            copyFileToUri(context, tmpOut, destUri)
            return Pair(origBytes, newBytes)
        } finally {
            try { tmpIn.delete() } catch (_: Exception) {}
            try { tmpOut.delete() } catch (_: Exception) {}
        }
    }

    /**
     * 100% Offline AES-256 PDF Password Protection.
     */
    fun protectPdf(
        context: Context,
        srcUri: Uri,
        destUri: Uri,
        userPassword: String,
        ownerPassword: String = userPassword,
        existingPassword: String? = null,
    ) {
        require(userPassword.isNotEmpty()) { context.getString(R.string.password_empty) }
        DocumentOpener.ensurePdfBox(context)
        val tmpIn = copyToTemp(context, srcUri, "enc_in", ".pdf")
        val tmpOut = File(context.cacheDir, "enc_out_${System.nanoTime()}.pdf")
        try {
            val doc = if (!existingPassword.isNullOrEmpty()) PDDocument.load(tmpIn, existingPassword) else PDDocument.load(tmpIn)
            doc.use { pd ->
                if (pd.isEncrypted) pd.isAllSecurityToBeRemoved = true
                val ap = AccessPermission()
                val spp = StandardProtectionPolicy(ownerPassword, userPassword, ap).apply {
                    encryptionKeyLength = 256
                }
                pd.protect(spp)
                pd.save(tmpOut)
            }
            copyFileToUri(context, tmpOut, destUri)
        } finally {
            try { tmpIn.delete() } catch (_: Exception) {}
            try { tmpOut.delete() } catch (_: Exception) {}
        }
    }

    /**
     * Stamp a clean 45-degree diagonal translucent text watermark across all pages 100% offline.
     */
    fun watermarkPdf(
        context: Context,
        srcUri: Uri,
        destUri: Uri,
        watermarkText: String,
        opacity: Float = 0.22f,
        colorInt: Int = Color.parseColor("#64748B"),
        password: String? = null,
    ): Int {
        val typed = PdfLabel.typed(watermarkText)
        require(typed.isNotEmpty()) { context.getString(R.string.words_empty) }
        DocumentOpener.ensurePdfBox(context)
        val tmpIn = copyToTemp(context, srcUri, "wm_in", ".pdf")
        val tmpOut = File(context.cacheDir, "wm_out_${System.nanoTime()}.pdf")
        var pageCount = 0
        try {
            val doc = if (!password.isNullOrEmpty()) PDDocument.load(tmpIn, password) else PDDocument.load(tmpIn)
            doc.use { pd ->
                val protection = PdfProtection.of(pd, tmpIn, password)
                pageCount = pd.numberOfPages
                val label = PdfLabel(pd, typed)
                for (i in 0 until pd.numberOfPages) {
                    val page = pd.getPage(i)
                    val box = page.cropBox ?: page.mediaBox
                    val pw = box.width
                    val ph = box.height
                    val ox = box.lowerLeftX
                    val oy = box.lowerLeftY
                    val targetW = pw * 0.68f
                    val fontSize = (targetW / label.width).coerceIn(20f, 84f)
                    val textW = label.width * fontSize
                    val cx = ox + pw / 2f
                    val cy = oy + ph / 2f
                    val angle = Math.toRadians(38.0)

                    PDPageContentStream(
                        pd,
                        page,
                        PDPageContentStream.AppendMode.APPEND,
                        true,
                        true
                    ).use { cs ->
                        cs.saveGraphicsState()
                        val gs = PDExtendedGraphicsState().apply {
                            nonStrokingAlphaConstant = opacity.coerceIn(0.06f, 0.85f)
                        }
                        cs.setGraphicsStateParameters(gs)
                        val m = Matrix.getRotateInstance(angle, cx, cy)
                        m.concatenate(Matrix.getTranslateInstance(-textW / 2f, -fontSize / 3f))
                        label.draw(cs, m, fontSize, colorInt)
                        cs.restoreGraphicsState()
                    }
                }
                protection?.applyTo(pd)
                pd.save(tmpOut)
            }
            copyFileToUri(context, tmpOut, destUri)
        } finally {
            try { tmpIn.delete() } catch (_: Exception) {}
            try { tmpOut.delete() } catch (_: Exception) {}
        }
        return pageCount
    }

    /**
     * Render a single PDF page at crisp 2.5x resolution and save as PNG or JPEG 100% offline.
     */
    fun exportPageAsImage(
        context: Context,
        srcUri: Uri,
        pageIndex: Int,
        destUri: Uri,
        format: Bitmap.CompressFormat = Bitmap.CompressFormat.PNG,
        password: String? = null,
    ): Pair<Int, Int> {
        val tmpIn = copyToTemp(context, srcUri, "exp_in", ".pdf")
        var decryptedTmp: File? = null
        try {
            val renderFile = if (!password.isNullOrEmpty()) {
                DocumentOpener.ensurePdfBox(context)
                val dec = File(context.cacheDir, "exp_dec_${System.nanoTime()}.pdf")
                PDDocument.load(tmpIn, password).use { doc ->
                    doc.isAllSecurityToBeRemoved = true
                    doc.save(dec)
                }
                decryptedTmp = dec
                dec
            } else {
                tmpIn
            }
            var pfd: ParcelFileDescriptor? = null
            var renderer: PdfRenderer? = null
            try {
                pfd = ParcelFileDescriptor.open(renderFile, ParcelFileDescriptor.MODE_READ_ONLY)
                renderer = PdfRenderer(pfd)
                require(renderer.pageCount > 0) { "PDF has no pages" }
                val safeIdx = pageIndex.coerceIn(0, renderer.pageCount - 1)
                val page = renderer.openPage(safeIdx)
                try {
                    val ptW = page.width.toFloat().coerceAtLeast(72f)
                    val ptH = page.height.toFloat().coerceAtLeast(72f)
                    val scale = (2400f / max(ptW, ptH)).coerceIn(0.1f, 3.0f)
                    val bmpW = (ptW * scale).toInt().coerceAtLeast(100)
                    val bmpH = (ptH * scale).toInt().coerceAtLeast(100)
                    val bmp = Bitmap.createBitmap(bmpW, bmpH, Bitmap.Config.ARGB_8888)
                    try {
                        Canvas(bmp).drawColor(Color.WHITE)
                        page.render(bmp, null, null, PdfRenderer.Page.RENDER_MODE_FOR_DISPLAY)
                        context.contentResolver.openOutputStream(destUri, "wt")?.use { out ->
                            bmp.compress(format, if (format == Bitmap.CompressFormat.PNG) 100 else 92, out)
                            out.flush()
                        } ?: throw IllegalStateException(context.getString(R.string.cant_write))
                    } finally {
                        bmp.recycle()
                    }
                    return Pair(bmpW, bmpH)
                } finally {
                    page.close()
                }
            } finally {
                try { renderer?.close() } catch (_: Exception) {}
                try { pfd?.close() } catch (_: Exception) {}
            }
        } finally {
            try { decryptedTmp?.delete() } catch (_: Exception) {}
            try { tmpIn.delete() } catch (_: Exception) {}
        }
    }

    private fun copyToTemp(context: Context, uri: Uri, prefix: String, ext: String): File {
        val f = File(context.cacheDir, "${prefix}_${System.nanoTime()}$ext")
        try {
            context.contentResolver.openInputStream(uri)?.use { input ->
                FileOutputStream(f).use { output -> input.copyTo(output, bufferSize = 65536) }
            } ?: throw IllegalStateException(context.getString(R.string.cant_read))
            return f
        } catch (e: Exception) {
            try { f.delete() } catch (_: Exception) {}
            throw e
        }
    }

    private fun copyFileToUri(context: Context, srcFile: File, destUri: Uri) {
        context.contentResolver.openOutputStream(destUri, "wt")?.use { out ->
            srcFile.inputStream().use { input -> input.copyTo(out, bufferSize = 65536) }
        } ?: throw IllegalStateException(context.getString(R.string.cant_write))
    }
}

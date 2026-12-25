// Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE.
package com.tempura446.zpdf

import android.content.Context
import android.graphics.Bitmap
import android.graphics.Color
import android.net.Uri
import androidx.test.core.app.ApplicationProvider
import com.tom_roush.pdfbox.cos.COSArray
import com.tom_roush.pdfbox.cos.COSDictionary
import com.tom_roush.pdfbox.cos.COSName
import com.tom_roush.pdfbox.cos.COSStream
import com.tom_roush.pdfbox.cos.COSString
import com.tom_roush.pdfbox.pdmodel.PDDocument
import com.tom_roush.pdfbox.pdmodel.PDPage
import com.tom_roush.pdfbox.pdmodel.PDPageContentStream
import com.tom_roush.pdfbox.pdmodel.PDResources
import com.tom_roush.pdfbox.pdmodel.common.PDRectangle
import com.tom_roush.pdfbox.pdmodel.encryption.AccessPermission
import com.tom_roush.pdfbox.pdmodel.encryption.InvalidPasswordException
import com.tom_roush.pdfbox.pdmodel.encryption.StandardProtectionPolicy
import com.tom_roush.pdfbox.pdmodel.font.PDType1Font
import com.tom_roush.pdfbox.pdmodel.graphics.image.LosslessFactory
import com.tom_roush.pdfbox.pdmodel.graphics.image.PDImageXObject
import com.tom_roush.pdfbox.text.PDFTextStripper
import java.io.File
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertTrue
import org.junit.Assert.fail
import org.junit.Before
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config

private const val SECRET = "SECRET-4711"

/** What a page tool takes out of a PDF is really gone, and what it doesn't touch stays. */
@RunWith(RobolectricTestRunner::class)
@Config(sdk = [34])
class PageToolsKeepAndRemoveTest {
    private val ctx: Context = ApplicationProvider.getApplicationContext()

    @Before
    fun setUp() = DocumentOpener.ensurePdfBox(ctx)

    private fun file(name: String) = File(ctx.cacheDir, name)

    private fun write(pd: PDDocument, page: PDPage, text: String, append: Boolean = false) {
        val mode = if (append) PDPageContentStream.AppendMode.APPEND else PDPageContentStream.AppendMode.OVERWRITE
        PDPageContentStream(pd, page, mode, false).use { cs ->
            cs.beginText()
            cs.setFont(PDType1Font.HELVETICA, 12f)
            cs.newLineAtOffset(72f, 700f)
            cs.showText(text)
            cs.endText()
        }
    }

    /** Page 1 holds the secret; pages 2 and 3 are public. [change] adds what ties them together. */
    private fun threePages(name: String, change: (PDDocument, List<PDPage>) -> Unit = { _, _ -> }): File {
        val out = file(name)
        PDDocument().use { pd ->
            val pages = List(3) { PDPage(PDRectangle.LETTER).also { page -> pd.addPage(page) } }
            write(pd, pages[0], SECRET)
            write(pd, pages[1], "Public two")
            write(pd, pages[2], "Public three")
            change(pd, pages)
            pd.save(out)
        }
        return out
    }

    private fun annotation(page: PDPage, subtype: String, build: COSDictionary.() -> Unit): COSDictionary {
        val a = COSDictionary().apply {
            setItem(COSName.TYPE, COSName.ANNOT)
            setItem(COSName.SUBTYPE, COSName.getPDFName(subtype))
            setItem(COSName.RECT, PDRectangle(50f, 50f, 20f, 20f).cosArray)
            build()
        }
        val all = page.cosObject.getDictionaryObject(COSName.ANNOTS) as? COSArray
            ?: COSArray().also { page.cosObject.setItem(COSName.ANNOTS, it) }
        all.add(a)
        return a
    }

    private fun pointTo(page: PDPage) = COSArray().apply { add(page.cosObject); add(COSName.getPDFName("Fit")) }

    private val ties: Map<String, (PDDocument, List<PDPage>) -> Unit> = mapOf(
        "a note that knows its page" to { _, p ->
            annotation(p[1], "Text") { setItem(COSName.P, p[1].cosObject); setString(COSName.CONTENTS, "hi") }
        },
        "a link to the page" to { _, p -> annotation(p[1], "Link") { setItem(COSName.DEST, pointTo(p[0])) } },
        "a link that does something" to { _, p ->
            annotation(p[1], "Link") {
                setItem(COSName.A, COSDictionary().apply { setItem(COSName.S, COSName.getPDFName("GoTo")); setItem(COSName.D, pointTo(p[0])) })
            }
        },
        "a reading path" to { _, p ->
            val one = COSDictionary().apply { setItem(COSName.P, p[0].cosObject) }
            val two = COSDictionary().apply { setItem(COSName.P, p[1].cosObject); setItem(COSName.N, one); setItem(COSName.getPDFName("V"), one) }
            p[1].cosObject.setItem(COSName.B, COSArray().apply { add(two) })
        },
        "a form field on both pages" to { _, p ->
            val field = COSDictionary().apply { setItem(COSName.FT, COSName.TX); setString(COSName.T, "name") }
            val kids = COSArray()
            for (i in 0..1) kids.add(
                annotation(p[i], "Widget") {
                    setItem(COSName.PARENT, field)
                    if (i == 0) setString(COSName.V, SECRET)
                }
            )
            field.setItem(COSName.KIDS, kids)
        },
    )

    /** Everything of [f] that can be read: streams and texts, wherever they are. */
    private fun holds(f: File, what: String, password: String = ""): Boolean = PDDocument.load(f, password).use { pd ->
        pd.document.objects.any { o ->
            val texts = ArrayList<String>()
            when (val b = o.`object`) {
                is COSStream -> texts.add(b.createInputStream().use { String(it.readBytes(), Charsets.ISO_8859_1) })
                is COSString -> texts.add(b.string)
            }
            (o.`object` as? COSDictionary)?.entrySet()?.forEach { (_, v) -> if (v is COSString) texts.add(v.string) }
            texts.any { it.contains(what) }
        }
    }

    private fun texts(f: File, password: String = ""): List<String> = PDDocument.load(f, password).use { pd ->
        (1..pd.numberOfPages).map { n -> PDFTextStripper().apply { startPage = n; endPage = n }.getText(pd).trim() }
    }

    private fun picture(): (Int) -> MobilePdfTools.PagePicture = {
        MobilePdfTools.PagePicture(Bitmap.createBitmap(306, 396, Bitmap.Config.ARGB_8888).apply { eraseColor(Color.WHITE) }, 612f, 792f)
    }

    @Test
    fun aRemovedPageIsReallyGone() {
        for ((what, tie) in ties) {
            val src = threePages("tied.pdf", tie)
            assertTrue(what, holds(src, SECRET))

            val organized = file("organized.pdf")
            MobilePdfTools.organizePages(ctx, Uri.fromFile(src), Uri.fromFile(organized), listOf(PageOrganizeOp(2), PageOrganizeOp(1)))
            assertEquals(what, listOf("Public three", "Public two"), texts(organized))
            assertFalse("deleting a page, with $what", holds(organized, SECRET))

            val extracted = file("extracted.pdf")
            MobilePdfTools.extractPages(ctx, Uri.fromFile(src), "2-3", Uri.fromFile(extracted))
            assertEquals(what, listOf("Public two", "Public three"), texts(extracted))
            assertFalse("taking pages out, with $what", holds(extracted, SECRET))
        }
    }

    @Test
    fun aBlackedOutPageIsReallyGone() {
        for ((what, tie) in ties) {
            val src = threePages("tied.pdf", tie)
            val out = file("redacted.pdf")
            val boxes = mapOf(0 to listOf(RedactionBox(0f, 0f, 1f, 0.5f)))
            assertEquals(1, MobilePdfTools.replaceRedactedPages(src, out, boxes, emptyMap(), null, picture = picture()))
            assertEquals(what, listOf("", "Public two", "Public three"), texts(out))
            assertFalse("blacking out, with $what", holds(out, SECRET))
        }
    }

    @Test
    fun aNoteOnABlackedOutPageCanStillBeRead() {
        val out = file("redacted.pdf")
        MobilePdfTools.replaceRedactedPages(
            threePages("plain.pdf"), out, mapOf(0 to listOf(RedactionBox(0f, 0f, 1f, 0.5f))),
            mapOf(0 to listOf(StickyNote(0.5f, 0.75f, "Ask Zoë"))), null, picture = picture(),
        )
        PDDocument.load(out).use { pd ->
            val note = pd.getPage(0).annotations.single()
            assertEquals("Ask Zoë", note.contents)
            assertEquals(306f, note.rectangle.lowerLeftX + 10f, 1f)
            assertEquals(198f, note.rectangle.lowerLeftY + 10f, 1f)
        }
    }

    @Test
    fun linksBetweenKeptPagesStillWork() {
        val src = threePages("links.pdf") { _, p ->
            annotation(p[1], "Link") { setItem(COSName.DEST, pointTo(p[2])) }
            annotation(p[1], "Link") { setItem(COSName.DEST, pointTo(p[0])) }
        }
        val out = file("links_out.pdf")
        MobilePdfTools.extractPages(ctx, Uri.fromFile(src), "2-3", Uri.fromFile(out))
        PDDocument.load(out).use { pd ->
            val links = pd.getPage(0).cosObject.getDictionaryObject(COSName.ANNOTS) as COSArray
            assertEquals("the link to the removed page is gone", 1, links.size())
            val dest = (links.getObject(0) as COSDictionary).getDictionaryObject(COSName.DEST) as COSArray
            assertTrue(dest.getObject(0) === pd.getPage(1).cosObject)
        }
    }

    /** One list of pictures and fonts for all pages, kept above them in the page tree. */
    private fun shared(name: String): File {
        val out = file(name)
        PDDocument().use { pd ->
            val pages = List(2) { PDPage(PDRectangle.LETTER).also { page -> pd.addPage(page) } }
            val res = PDResources()
            res.put(COSName.getPDFName("F1"), PDType1Font.HELVETICA)
            for ((i, colour) in listOf(Color.RED, Color.BLUE).withIndex()) {
                val bmp = Bitmap.createBitmap(9 + i, 9, Bitmap.Config.ARGB_8888).apply { eraseColor(colour) }
                res.put(COSName.getPDFName("Pic$i"), LosslessFactory.createFromImage(pd, bmp))
                val stream = com.tom_roush.pdfbox.pdmodel.common.PDStream(pd)
                stream.createOutputStream().use { it.write("BT /F1 12 Tf 72 700 Td (Page $i) Tj ET q 50 0 0 50 72 72 cm /Pic$i Do Q".toByteArray()) }
                pages[i].setContents(stream)
                pages[i].cosObject.removeItem(COSName.RESOURCES)
            }
            (pages[0].cosObject.getDictionaryObject(COSName.PARENT) as COSDictionary).setItem(COSName.RESOURCES, res.cosObject)
            pd.save(out)
        }
        return out
    }

    @Test
    fun fontsAndPicturesAPageInheritsComeAlongAndOthersDont() {
        val out = file("shared_out.pdf")
        MobilePdfTools.extractPages(ctx, Uri.fromFile(shared("shared.pdf")), "2", Uri.fromFile(out))
        assertEquals(listOf("Page 1"), texts(out))
        PDDocument.load(out).use { pd ->
            val res = pd.getPage(0).resources
            assertNotNull(res.getFont(COSName.getPDFName("F1")))
            assertEquals(10, (res.getXObject(COSName.getPDFName("Pic1")) as PDImageXObject).width)
            val widths = pd.document.objects.mapNotNull { (it.`object` as? COSStream)?.getInt(COSName.WIDTH, -1) }.filter { it > 0 }
            assertEquals("the removed page's picture is gone", setOf(10), widths.toSet())
        }
    }

    private fun protect(src: File, user: String, owner: String, allow: AccessPermission = AccessPermission()): File {
        val out = file("protected_${src.name}")
        PDDocument.load(src).use { pd ->
            pd.protect(StandardProtectionPolicy(owner, user, allow).apply { encryptionKeyLength = 128 })
            pd.save(out)
        }
        return out
    }

    private fun opens(f: File, password: String): Boolean =
        try { PDDocument.load(f, password).use { true } } catch (_: InvalidPasswordException) { false }

    @Test
    fun aProtectedPdfStaysProtected() {
        val src = Uri.fromFile(protect(threePages("plain.pdf"), "pässword", "boss"))
        val out = file("kept.pdf")
        val to = Uri.fromFile(out)
        val marks = mapOf(0 to listOf(InkStroke(listOf(0.1f to 0.1f, 0.5f to 0.5f), Color.RED, 0.01f)))
        val tools = mapOf<String, () -> Unit>(
            "marks" to { MobilePdfTools.burnInkAnnotations(ctx, src, to, marks, "pässword") },
            "page changes" to { MobilePdfTools.organizePages(ctx, src, to, listOf(PageOrganizeOp(1)), "pässword") },
            "compressing" to { MobilePdfTools.compressPdf(ctx, src, to, password = "pässword") },
            "a watermark" to { MobilePdfTools.watermarkPdf(ctx, src, to, "COPY", password = "pässword") },
        )
        for ((what, run) in tools) {
            out.delete()
            run()
            assertFalse("$what: opens without the password", opens(out, ""))
            assertTrue("$what: the password no longer works", opens(out, "pässword"))
            assertTrue(what, texts(out, "pässword").any { it.contains("Public two") })
        }
    }

    @Test
    fun limitsOnPrintingAndCopyingStay() {
        val none = AccessPermission().apply { setCanPrint(false); setCanExtractContent(false) }
        val src = protect(threePages("plain.pdf"), "", "boss", none)
        val out = file("limits.pdf")
        MobilePdfTools.extractPages(ctx, Uri.fromFile(src), "2", Uri.fromFile(out))
        PDDocument.load(out).use { pd ->
            assertTrue(pd.isEncrypted)
            assertFalse(pd.currentAccessPermission.canPrint())
            assertFalse(pd.currentAccessPermission.canExtractContent())
            assertTrue(pd.currentAccessPermission.canModify())
        }
        // Opened with the password that sets the limits: opening it still needs none.
        MobilePdfTools.organizePages(ctx, Uri.fromFile(src), Uri.fromFile(out), listOf(PageOrganizeOp(1)), "boss")
        assertTrue(opens(out, ""))
        assertTrue(opens(out, "boss"))
    }

    @Test
    fun allLettersAreWrittenAsTyped() {
        val src = threePages("plain.pdf")
        val out = file("letters.pdf")
        fun stamped(text: String): List<String> {
            MobilePdfTools.burnInkAnnotations(
                ctx, Uri.fromFile(src), Uri.fromFile(out), emptyMap(),
                textStampsByPage = mapOf(1 to listOf(TextStamp(0.2f, 0.5f, text, Color.BLUE))),
            )
            return texts(out)[1].lines()
        }
        assertTrue(stamped("José Müller, 5 €").contains("José Müller, 5 €"))
        assertTrue("an accent typed on its own", stamped("Jose\u0301").contains("José"))
        // Letters the PDF's own font doesn't have are drawn by the phone.
        for (text in listOf("Łukasz", "Наталья", "山田")) {
            assertFalse(stamped(text).any { it.contains("?") })
            PDDocument.load(out).use { pd ->
                val res = pd.getPage(1).resources
                val pictures = res.xObjectNames.mapNotNull { res.getXObject(it) as? PDImageXObject }
                assertEquals(text, 1, pictures.size)
                assertTrue(text, pictures[0].softMask != null)
            }
        }
        MobilePdfTools.watermarkPdf(ctx, Uri.fromFile(src), Uri.fromFile(out), "PRIVÉ")
        assertTrue(texts(out)[1].replace(Regex("\\s"), "").contains("PRIVÉ"))
        MobilePdfTools.watermarkPdf(ctx, Uri.fromFile(src), Uri.fromFile(out), "機密")
        PDDocument.load(out).use { pd -> assertTrue(pd.pages.all { it.resources.xObjectNames.any() }) }
        try {
            MobilePdfTools.watermarkPdf(ctx, Uri.fromFile(src), Uri.fromFile(out), " \n ")
            fail("an empty watermark")
        } catch (_: IllegalArgumentException) {
        }
    }

    @Test
    fun redactionScrubsHiddenMetadata() {
        val src = threePages("hidden_meta.pdf") { pd, pages ->
            pd.documentInformation.title = "Confidential $SECRET"
            pd.documentInformation.author = "Agent $SECRET"
            pd.documentInformation.keywords = SECRET
            pages[1].cosObject.setItem(
                COSName.getPDFName("PieceInfo"),
                COSDictionary().apply { setString(COSName.getPDFName("Private"), SECRET) },
            )
        }
        val out = file("hidden_meta_redacted.pdf")
        MobilePdfTools.replaceRedactedPages(
            src,
            out,
            mapOf(0 to listOf(RedactionBox(0.05f, 0.05f, 0.95f, 0.25f))),
            emptyMap(),
            null,
        ) {
            MobilePdfTools.PagePicture(
                Bitmap.createBitmap(100, 140, Bitmap.Config.ARGB_8888),
                612f,
                792f,
            )
        }
        assertFalse("hidden metadata must be scrubbed after redaction", holds(out, SECRET))
        assertEquals(3, PDDocument.load(out).use { it.numberOfPages })
    }
}

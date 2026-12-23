// Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE.
package com.tempura446.zpdf

import android.content.Context
import android.graphics.Bitmap
import android.net.Uri
import android.print.PageRange
import androidx.test.core.app.ApplicationProvider
import com.tom_roush.pdfbox.cos.COSArray
import com.tom_roush.pdfbox.cos.COSName
import com.tom_roush.pdfbox.cos.COSString
import com.tom_roush.pdfbox.pdmodel.PDDocument
import com.tom_roush.pdfbox.pdmodel.PDPage
import com.tom_roush.pdfbox.pdmodel.PDResources
import com.tom_roush.pdfbox.pdmodel.common.PDRectangle
import com.tom_roush.pdfbox.pdmodel.font.PDType1Font
import com.tom_roush.pdfbox.pdmodel.interactive.form.PDAcroForm
import com.tom_roush.pdfbox.pdmodel.interactive.form.PDChoice
import com.tom_roush.pdfbox.pdmodel.interactive.form.PDComboBox
import com.tom_roush.pdfbox.pdmodel.interactive.form.PDListBox
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config
import java.io.File

class DocumentEngineAndToolsTest {

    @Test
    fun buildSnippetHighlightsAndCounts() {
        val txt = "Reader makes reading PDFs effortless. A second PDF mention here."
        val hit = buildSnippet(txt, "pdf")
        assertNotNull(hit)
        assertEquals(2, hit!!.second)
        assertTrue(hit.first.contains("PDF"))
        assertNull(buildSnippet(txt, "nonexistent"))
        assertNull(buildSnippet(txt, "   "))
    }

    @Test
    fun cbzNaturalSortOrdersNumbersProperly() {
        val names = listOf("page10.png", "page2.png", "page1.png", "page20.png")
        val sorted = names.sortedWith { a, b ->
            val ka = CbzOfflineDocument.naturalKey(a)
            val kb = CbzOfflineDocument.naturalKey(b)
            val n = minOf(ka.size, kb.size)
            for (i in 0 until n) {
                val c = ka[i].compareTo(kb[i])
                if (c != 0) return@sortedWith c
            }
            ka.size.compareTo(kb.size)
        }
        assertEquals(listOf("page1.png", "page2.png", "page10.png", "page20.png"), sorted)
    }

    @Test
    fun epubHtmlStrippingAndPagination() {
        val stripped = EpubOfflineDocument.stripHtml(
            "<html><script>alert(1)</script><body><h1>Chapter 1 &mdash; Dawn</h1>" +
                "<p>Hello &amp; welcome, &ldquo;reader&rdquo;&#8217;s delight&#x2026;</p></body></html>"
        )
        assertFalse(stripped.contains("alert"))
        assertTrue(stripped.contains("Chapter 1 \u2014 Dawn"))
        assertTrue(stripped.contains("Hello & welcome, \u201Creader\u201D\u2019s delight\u2026"))

        val longText = List(50) { "Paragraph $it has enough words to span across pages smoothly." }.joinToString("\n\n")
        val pages = EpubOfflineDocument.paginateText(longText, charsPerPage = 400)
        assertTrue(pages.size >= 4)
    }

    @Test
    fun fb2ParsingExtractsTitleSectionsAndPoem() {
        val sampleFb2 = """<?xml version="1.0" encoding="utf-8"?>
<!DOCTYPE FictionBook SYSTEM "file:///etc/passwd">
<FictionBook>
  <description><title-info><book-title>Starlight Odyssey</book-title></title-info></description>
  <body>
    <section>
      <title><p>Part I</p></title>
      <epigraph><p>Look upward.</p></epigraph>
      <p>The ship left orbit at dawn.</p>
      <poem><stanza><v>Stars burn bright</v><v>Through endless night</v></stanza></poem>
      <section>
        <title><p>Scene One</p></title>
        <p>Sensors detected a distant beacon.</p>
      </section>
    </section>
  </body>
</FictionBook>"""
        val (pages, toc) = Fb2OfflineDocument.parseFb2Xml(sampleFb2)
        val combined = pages.joinToString("\n")
        assertTrue(combined.contains("Part I"))
        assertTrue(combined.contains("Look upward."))
        assertTrue(combined.contains("Stars burn bright"))
        assertTrue(combined.contains("Sensors detected a distant beacon."))
        assertEquals(2, toc.size)
        assertEquals("Part I", toc[0].title)
        assertEquals(0, toc[0].level)
        assertEquals("Scene One", toc[1].title)
        assertEquals(1, toc[1].level)
    }

    @Test
    fun parsePageSpecHandlesRangesDuplicatesAndBounds() {
        assertEquals(listOf(0, 1, 2, 4, 8), MobilePdfTools.parsePageSpec("1-3; 5, 3, 9, 99", 10))
        assertEquals(listOf(2, 3, 4), MobilePdfTools.parsePageSpec("5-3", 10))
        assertTrue(MobilePdfTools.parsePageSpec("1-2", 0).isEmpty())
    }
}

@RunWith(RobolectricTestRunner::class)
@Config(sdk = [34])
class DocumentEngineAndToolsRoboTest {

    @Test
    fun detectFormatCacheAndPrintPageRanges() {
        val ctx: Context = ApplicationProvider.getApplicationContext()
        assertEquals("PDF", DocumentOpener.detectFormat(ctx, Uri.parse("content://docs/a.pdf"), "report.pdf"))
        assertEquals("CBZ", DocumentOpener.detectFormat(ctx, Uri.parse("content://docs/manga.cbz"), "ch01.cbz"))
        assertEquals("EPUB", DocumentOpener.detectFormat(ctx, Uri.parse("content://docs/book.epub"), "book.epub"))
        assertEquals("FB2", DocumentOpener.detectFormat(ctx, Uri.parse("content://docs/novel.fb2"), "novel.fb2"))
        assertEquals("FB2", DocumentOpener.detectFormat(ctx, Uri.parse("content://docs/novel.fb2.zip"), "novel.fb2.zip"))
        assertEquals("DOCX", DocumentOpener.detectFormat(ctx, Uri.parse("content://docs/memo.docx"), "memo.docx"))
        assertEquals("TXT", DocumentOpener.detectFormat(ctx, Uri.parse("content://docs/notes.md"), "notes.md"))
        assertEquals("IMG", DocumentOpener.detectFormat(ctx, Uri.parse("content://docs/photo.webp"), "photo.webp"))

        val cache = PageBitmapCache(1024 * 1024)
        val bmp = Bitmap.createBitmap(32, 32, Bitmap.Config.ARGB_8888)
        val key = cache.key(0, 1080, crop = false, rot = 0)
        cache.put(key, bmp)
        assertNotNull(cache.get(key))
        cache.trimToHalf()
        cache.clear()
        assertNull(cache.get(key))

        assertTrue(isAllPagesSelected(arrayOf(PageRange.ALL_PAGES), 5))
        assertTrue(isAllPagesSelected(arrayOf(PageRange(0, 4)), 5))
        assertFalse(isAllPagesSelected(arrayOf(PageRange(1, 2)), 5))
        assertEquals(listOf(1, 2, 4), expandPageRanges(arrayOf(PageRange(1, 2), PageRange(4, 4)), 6))

        assertEquals(300, computePrintTargetDpi(null, null))
        assertEquals(300, computePrintTargetDpi(150, 150))
        assertEquals(600, computePrintTargetDpi(600, 600))
        assertEquals(600, computePrintTargetDpi(1200, 1200))

        assertEquals(2550, computePrintRenderWidthPx(8500, 300))
        assertEquals(5100, computePrintRenderWidthPx(8500, 600))
        assertEquals(2400, computePrintRenderWidthPx(8500, 300, leftMarginMils = 250, rightMarginMils = 250))

        val fit = computeFitToPageLayout(
            pageWidthPt = 612,
            pageHeightPt = 792,
            leftMarginPt = 18f,
            topMarginPt = 18f,
            rightMarginPt = 18f,
            bottomMarginPt = 18f,
            bmpWidth = 1200,
            bmpHeight = 1800,
        )
        assertEquals(576f, fit.contentWidthPt, 0.1f)
        assertEquals(756f, fit.contentHeightPt, 0.1f)
        val drawnW = 1200f * fit.scale
        val drawnH = 1800f * fit.scale
        assertTrue(drawnW <= fit.contentWidthPt + 0.1f)
        assertTrue(drawnH <= fit.contentHeightPt + 0.1f)
        assertTrue(fit.translateX >= 18f - 0.1f)
        assertTrue(fit.translateY >= 18f - 0.1f)
        assertEquals(18f + (576f - drawnW) / 2f, fit.translateX, 0.1f)
        assertEquals(18f + (756f - drawnH) / 2f, fit.translateY, 0.1f)
    }

    @Test
    fun dropdownsShowAndKeepWhatIsChosen() {
        val ctx: Context = ApplicationProvider.getApplicationContext()
        DocumentOpener.ensurePdfBox(ctx)
        val src = File(ctx.cacheDir, "choices.pdf")
        PDDocument().use { pd ->
            val page = PDPage(PDRectangle.LETTER)
            pd.addPage(page)
            val form = PDAcroForm(pd)
            pd.documentCatalog.acroForm = form
            form.defaultResources = PDResources().apply { put(COSName.getPDFName("Helv"), PDType1Font.HELVETICA) }
            form.defaultAppearance = "/Helv 10 Tf 0 g"
            fun add(field: PDChoice, name: String, y: Float) {
                field.partialName = name
                field.setOptions(listOf("Red", "Green", "Blue"))
                field.widgets[0].rectangle = PDRectangle(72f, y, 150f, 40f)
                field.widgets[0].page = page
                page.annotations.add(field.widgets[0])
                form.fields.add(field)
            }
            val colour = PDComboBox(form)
            add(colour, "Colour", 600f)
            colour.setValue("Green")
            add(PDComboBox(form), "Empty", 540f)
            val several = PDListBox(form).apply { isMultiSelect = true }
            add(several, "Several", 480f)
            several.cosObject.setItem(COSName.V, COSArray().apply { add(COSString("Red")); add(COSString("Blue")) })
            pd.save(src)
        }
        val shown = MobilePdfTools.inspectFormFields(ctx, Uri.fromFile(src)).associate { it.fullyQualifiedName to it.value }
        assertEquals(mapOf("Colour" to "Green", "Empty" to "", "Several" to "Red"), shown)

        fun saved(values: Map<String, String>): Map<String, List<String>> {
            val out = File(ctx.cacheDir, "choices_out.pdf")
            MobilePdfTools.fillFormFields(ctx, Uri.fromFile(src), Uri.fromFile(out), values)
            return PDDocument.load(out).use { pd ->
                pd.documentCatalog.acroForm.fields.associate { it.partialName to (it as PDChoice).value.filter { v -> v.isNotEmpty() } }
            }
        }
        // Saved as it was shown, nothing changes: both choices of a list are still there.
        assertEquals(
            mapOf("Colour" to listOf("Green"), "Empty" to emptyList(), "Several" to listOf("Red", "Blue")),
            saved(shown),
        )
        // Another choice, and none.
        assertEquals(listOf("Blue"), saved(shown + ("Colour" to "Blue"))["Colour"])
        assertEquals(emptyList<String>(), saved(shown + ("Colour" to ""))["Colour"])
    }
}

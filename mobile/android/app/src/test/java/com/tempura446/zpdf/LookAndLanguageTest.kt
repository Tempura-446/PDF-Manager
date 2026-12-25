// Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE.
package com.tempura446.zpdf

import android.app.Activity
import android.content.Context
import android.content.Intent
import android.net.Uri
import android.os.Looper
import android.view.View
import android.view.ViewGroup
import android.widget.EditText
import android.widget.HorizontalScrollView
import android.widget.TextView
import androidx.appcompat.app.AppCompatDelegate
import androidx.core.os.LocaleListCompat
import androidx.test.core.app.ApplicationProvider
import java.io.File
import java.io.FileNotFoundException
import java.net.ConnectException
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.Robolectric
import org.robolectric.RobolectricTestRunner
import org.robolectric.Shadows.shadowOf
import org.robolectric.annotation.Config
import org.robolectric.annotation.GraphicsMode
import org.robolectric.shadows.ShadowDialog

/** Day and night and another language: the open screens follow at once and lose nothing. */
@RunWith(RobolectricTestRunner::class)
@Config(sdk = [32])  // (from Android 13 on, Android itself keeps the language and tells the app)
class LookAndLanguageTest {
    private val ctx: Context = ApplicationProvider.getApplicationContext()

    @After
    fun likeThePhoneAgain() {
        AppCompatDelegate.setDefaultNightMode(AppCompatDelegate.MODE_NIGHT_FOLLOW_SYSTEM)
        AppCompatDelegate.setApplicationLocales(LocaleListCompat.getEmptyLocaleList())
    }

    private fun settle() = shadowOf(Looper.getMainLooper()).idle()

    private fun reader(): OfflinePdfActivity {
        val file = File(ctx.cacheDir, "doc.txt").apply { writeText("Some text to read.") }
        val intent = Intent(ctx, OfflinePdfActivity::class.java)
            .putExtra(OfflinePdfActivity.EXTRA_PDF_URI, Uri.fromFile(file).toString())
        val activity = Robolectric.buildActivity(OfflinePdfActivity::class.java, intent).setup().get()
        repeat(100) { if (words(activity).none { "1 / 1" in it }) { Thread.sleep(20); settle() } }
        return activity
    }

    private fun views(v: View): List<View> =
        listOf(v) + if (v is ViewGroup) (0 until v.childCount).flatMap { views(v.getChildAt(it)) } else emptyList()

    /** All words on the screen, the ones read aloud for pictures too. */
    private fun words(activity: Activity): List<String> = views(activity.window.decorView).flatMap {
        listOfNotNull((it as? TextView)?.text?.toString(), it.contentDescription?.toString())
    }

    @Test
    fun theReaderKeepsItsPageAndMarksWhenTheNightBegins() {
        val activity = reader()
        activity.inkOverlay.addTextStamp(0.2f, 0.3f, "José")
        assertFalse(UiTokens.of(activity.skin).dark)
        assertTrue("Page 1 / 1" in words(activity))
        AppLook.setNightMode(ctx, AppCompatDelegate.MODE_NIGHT_YES)
        settle()
        assertTrue(UiTokens.of(activity.skin).dark)
        assertFalse(activity.isDestroyed)
        assertTrue(activity.inkOverlay.hasAnyStrokes())
        assertEquals(1, words(activity).count { it == "Page 1 / 1" })
        assertEquals(1, words(activity).count { it == "TXT" })
    }

    @Test
    fun aNightPageIsDarkAllAroundAndTheLibraryIsNot() {
        ctx.getSharedPreferences("zpdf_reader_prefs", Context.MODE_PRIVATE).edit()
            .putInt("theme_mode", OfflinePdfActivity.THEME_NIGHT).commit()
        val library = Robolectric.buildActivity(MainActivity::class.java).setup().get()
        assertTrue(UiTokens.of(reader().skin).dark)
        assertFalse(UiTokens.of(library).dark)
        assertFalse(UiTokens.of(Robolectric.buildActivity(MainActivity::class.java).setup().get()).dark)
    }

    @Test
    fun thePagesOwnNightComesAndGoesWithTheMarksKept() {
        val activity = reader()
        activity.inkOverlay.addTextStamp(0.2f, 0.3f, "José")
        val seen = ArrayList<Boolean>()
        for (name in listOf("Light", "Sepia", "Night", "Black")) {
            seen.add(UiTokens.of(activity.skin).dark)
            views(activity.window.decorView).filterIsInstance<TextView>().last { it.text.toString() == name }.performClick()
            settle()
        }
        assertEquals(listOf(false, false, true, true), seen)
        assertFalse(UiTokens.of(activity.skin).dark)
        assertTrue(activity.inkOverlay.hasAnyStrokes())
        assertTrue("Page 1 / 1" in words(activity))
    }

    @Test
    fun likeThePhoneIsWhatThePhoneHas() {
        val library = Robolectric.buildActivity(MainActivity::class.java).setup().get()
        for ((mode, dark) in listOf(
            AppCompatDelegate.MODE_NIGHT_YES to true,
            AppCompatDelegate.MODE_NIGHT_FOLLOW_SYSTEM to false,
            AppCompatDelegate.MODE_NIGHT_NO to false,
            AppCompatDelegate.MODE_NIGHT_YES to true,
            AppCompatDelegate.MODE_NIGHT_NO to false,
        )) {
            AppLook.setNightMode(ctx, mode)
            settle()
            assertEquals(dark, UiTokens.of(library).dark)
            assertEquals(mode, AppLook.nightMode(ctx))
        }
    }

    @Test
    fun theScannersStayDark() {
        AppLook.setNightMode(ctx, AppCompatDelegate.MODE_NIGHT_NO)
        assertTrue(UiTokens.of(Robolectric.buildActivity(CameraScannerActivity::class.java).create().get()).dark)
        assertTrue(UiTokens.of(Robolectric.buildActivity(QrPairScannerActivity::class.java).create().get()).dark)
    }

    @Test
    fun theLibraryFollowsWithItsSearchAndItsOpenSettings() {
        val activity = Robolectric.buildActivity(MainActivity::class.java).setup().get()
        fun search() = views(activity.window.decorView).filterIsInstance<EditText>().single()
        search().setText("lease")
        views(activity.window.decorView).single { it.contentDescription == "Settings" }.performClick()
        settle()
        val before = ShadowDialog.getLatestDialog()
        AppLook.setNightMode(ctx, AppCompatDelegate.MODE_NIGHT_YES)
        settle()
        assertTrue(UiTokens.of(activity).dark)
        assertEquals("lease", search().text.toString())
        assertFalse(before.isShowing)
        assertTrue(ShadowDialog.getLatestDialog().isShowing)

        AppLook.setLanguage(1)
        settle()
        assertEquals("lease", search().text.toString())
        assertTrue("Bibliothek" in words(activity))
        assertFalse("Library" in words(activity))
        val shown = views(ShadowDialog.getLatestDialog().window!!.decorView).filterIsInstance<TextView>().map { it.text.toString() }
        assertTrue(shown.toString(), "Sprache: Deutsch" in shown)
        assertEquals(1, AppLook.language())
    }

    @Test
    fun theChosenLanguageIsThereAtOnceAndLosesNothing() {
        val activity = reader()
        activity.inkOverlay.addTextStamp(0.2f, 0.3f, "José")
        val pages = listOf("Page 1 / 1", "Seite 1 / 1", "Página 1 / 1", "Page 1 / 1", "第 1 / 1 页")
        for ((i, page) in pages.withIndex()) {
            AppLook.setLanguage(i)
            settle()
            assertTrue("$page in ${words(activity)}", page in words(activity))
            assertEquals(i, AppLook.language())
        }
        assertTrue(activity.inkOverlay.hasAnyStrokes())
        AppLook.setLanguage(-1)
        settle()
        assertTrue("Page 1 / 1" in words(activity))
        assertEquals(-1, AppLook.language())
    }

    @Test
    fun whatWentWrongIsSaidInWords() {
        assertEquals("the file can't be read", FileNotFoundException("open failed: ENOENT").said(ctx))
        assertEquals("the computer doesn't answer", ConnectException("ECONNREFUSED").said(ctx))
        assertEquals("the PDF is protected with a password", PdfPasswordRequiredException().said(ctx))
        assertEquals("IllegalStateException", IllegalStateException().said(ctx))
        assertTrue("403" in ComputerSaidNoException(403).said(ctx))
        assertNull(IllegalStateException().message)
        assertNotNull(ctx.getString(R.string.pages_left))
    }

    /** What of [root]'s words is cut off or torn in two, when the window is as narrow as the smaller phones are. */
    private fun cutOff(root: View): List<String> {
        val wide = ctx.resources.displayMetrics.widthPixels
        root.measure(
            View.MeasureSpec.makeMeasureSpec(wide, View.MeasureSpec.EXACTLY),
            View.MeasureSpec.makeMeasureSpec(4 * wide, View.MeasureSpec.EXACTLY),
        )
        root.layout(0, 0, wide, 4 * wide)
        return views(root).filterIsInstance<TextView>().filter { v ->
            val lines = v.layout ?: return@filter false
            val seen = generateSequence(v as View) { it.parent as? View }.all { it.visibility == View.VISIBLE && it.alpha > 0f }
            val inScroll = generateSequence(v.parent) { it.parent }.any { it is HorizontalScrollView }
            val outside = generateSequence(v as View) { it.parent as? View }.takeWhile { it !== root }.sumOf { it.left } + v.width > wide
            val words = v.text.toString()
            val torn = (1 until lines.lineCount).any { lines.getLineStart(it).let { at -> words[at - 1].isLetter() && words[at].isLetter() && words[at].code < 0x2E80 } }
            seen && (torn || (0 until lines.lineCount).any { lines.getEllipsisCount(it) > 0 } ||
                lines.height > v.height - v.compoundPaddingTop - v.compoundPaddingBottom ||
                (!inScroll && outside) || v.width == 0)
        }.map { it.text.toString() }.filter { it.isNotBlank() }
    }

    @Test
    @GraphicsMode(GraphicsMode.Mode.NATIVE)
    @Config(qualifiers = "w360dp-h740dp-xhdpi")
    fun everyNameFitsOnANarrowPhone() {
        val library = Robolectric.buildActivity(MainActivity::class.java).setup().get()
        val reader = reader()
        val wrong = ArrayList<String>()
        for (language in AppLook.LANGUAGES.indices) {
            AppLook.setLanguage(language)
            settle()
            fun fits(what: String, root: View) =
                cutOff(root).forEach { wrong.add("${AppLook.LANGUAGES[language].first} $what: $it") }
            fun sheet(what: String, open: () -> Unit) {
                open()
                settle()
                ShadowDialog.getLatestDialog().let { fits(what, it.window!!.decorView); it.dismiss() }
                settle()
            }
            fits("library", library.window.decorView)
            sheet("settings") { AppSettingsSheet.show(library) }
            sheet("tools") { OfflineToolsSheet.show(library) }
            sheet("computer") { DesktopHubSheet.show(library) }
            for (name in listOf("showSettingsSheet", "showSearchSheet", "showThumbnailGridSheet", "showPageTextSheet", "showTocSheet")) {
                sheet(name) {
                    OfflinePdfActivity::class.java.getDeclaredMethod(name).apply { isAccessible = true }.invoke(reader)
                }
            }
            sheet("signatures") { ReaderSheets.showSignatureLibrarySheet(reader) {} }
            sheet("text") { ReaderSheets.promptTextStamp(reader, .1f, .1f) }
            views(reader.window.decorView).single { it.visibility == View.GONE && (it as? ViewGroup)?.getChildAt(0) is HorizontalScrollView }.let { bar ->
                bar.visibility = View.VISIBLE
                fits("marking", reader.window.decorView)
                bar.visibility = View.GONE
            }
            for (scanner in listOf(CameraScannerActivity::class.java, QrPairScannerActivity::class.java)) {
                val root = Robolectric.buildActivity(scanner).create().start().get().window.decorView
                views(root).forEach { it.visibility = View.VISIBLE }
                fits(scanner.simpleName, root)
            }
        }
        assertEquals(emptyList<String>(), wrong)
    }
}

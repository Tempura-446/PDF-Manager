// Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE.
package com.tempura446.zpdf

import android.app.Activity
import android.content.Context
import android.content.Intent
import android.content.pm.ActivityInfo
import android.graphics.Color
import android.net.Uri
import android.os.Bundle
import android.widget.TextView
import androidx.activity.ComponentActivity
import androidx.appcompat.app.AlertDialog
import androidx.test.core.app.ApplicationProvider
import java.io.File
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
import org.robolectric.android.controller.ActivityController
import org.robolectric.annotation.Config
import org.robolectric.shadows.ShadowDialog

/** Back, a closed app and a changed screen don't take scans and marks along. */
@RunWith(RobolectricTestRunner::class)
@Config(sdk = [34])
class UnsavedWorkTest {
    private val ctx: Context = ApplicationProvider.getApplicationContext()

    private fun reader(state: Bundle? = null): ActivityController<OfflinePdfActivity> {
        val file = File(ctx.cacheDir, "doc.txt").apply { writeText("Some text to read.") }
        val intent = Intent(ctx, OfflinePdfActivity::class.java)
            .putExtra(OfflinePdfActivity.EXTRA_PDF_URI, Uri.fromFile(file).toString())
        val at = Robolectric.buildActivity(OfflinePdfActivity::class.java, intent)
        return if (state == null) at.setup() else at.create(state).start().restoreInstanceState(state).resume()
    }

    private fun scanner(state: Bundle? = null): ActivityController<CameraScannerActivity> =
        Robolectric.buildActivity(CameraScannerActivity::class.java).create(state).start()

    private fun back(activity: ComponentActivity) = activity.onBackPressedDispatcher.onBackPressed()

    private fun question(): AlertDialog? = (ShadowDialog.getLatestDialog() as? AlertDialog)?.takeIf { it.isShowing }

    private fun press(which: Int) {
        question()!!.getButton(which).performClick()
        shadowOf(android.os.Looper.getMainLooper()).idle()
    }

    private fun saved(at: ActivityController<out Activity>) = Bundle().also { at.saveInstanceState(it) }

    @Test
    fun theReaderAsksBeforeItLosesMarks() {
        val activity = reader().get()
        activity.inkOverlay.addTextStamp(0.2f, 0.3f, "José")
        back(activity)
        assertFalse(activity.isFinishing)
        assertNotNull(question())
        press(AlertDialog.BUTTON_NEUTRAL)  // keep working
        assertFalse(activity.isFinishing)
        assertTrue(activity.inkOverlay.hasAnyStrokes())
        back(activity)
        press(AlertDialog.BUTTON_NEGATIVE)  // throw away
        assertTrue(activity.isFinishing)
    }

    @Test
    fun withoutMarksTheReaderJustCloses() {
        val activity = reader().get()
        back(activity)
        assertNull(question())
        assertTrue(activity.isFinishing)
    }

    @Test
    fun marksOutliveAClosedApp() {
        val first = reader()
        val overlay = first.get().inkOverlay
        overlay.setCurrentPage(2)
        overlay.addTextStamp(0.2f, 0.3f, "José ✓")
        overlay.addStickyNote(0.5f, 0.6f, "Ask \"Bo\"\nsoon")
        overlay.stampSavedSignature(0.5f, 0.5f, SavedSignature("s", "Me", listOf(listOf(0f to 0f, 1f to 1f))))
        val state = saved(first)
        first.pause().stop().destroy()

        val again = reader(state).get().inkOverlay
        assertEquals(overlay.getAllTextStamps(), again.getAllTextStamps())
        assertEquals(overlay.getAllStickyNotes(), again.getAllStickyNotes())
        assertEquals(overlay.getAllStrokes(), again.getAllStrokes())
        again.setCurrentPage(2)
        assertTrue(again.undoLastStroke())
    }

    @Test
    fun marksAreWrittenAndReadAsTheyWere() {
        val marks = InkMarks(
            strokes = mapOf(0 to listOf(InkStroke(listOf(0.125f to 0.5f, 0.25f to 0.75f), Color.RED, 0.0055f, true))),
            stamps = mapOf(3 to listOf(TextStamp(0.1f, 0.2f, "山田", Color.BLUE, 0.03f))),
            notes = mapOf(3 to listOf(StickyNote(0.5f, 0.5f, "a\nb"))),
            redactions = mapOf(9 to listOf(RedactionBox(0.1f, 0.2f, 0.3f, 0.4f))),
        )
        assertEquals(marks, InkMarks.fromJson(marks.toJson()))
        assertNull(InkMarks.fromJson("not json"))
    }

    private fun page(n: Int): Uri {
        val dir = File(ctx.cacheDir, "pro_scans").apply { mkdirs() }
        return Uri.fromFile(File(dir, "page_$n.jpg").apply { writeText("x") })
    }

    @Test
    fun theScannerAsksBeforeItLosesPages() {
        val activity = scanner().get()
        activity.processedPageUris.addAll(listOf(page(1), page(2)))
        back(activity)
        assertFalse(activity.isFinishing)
        assertEquals("Throw away 2 scanned pages?", question()!!.findViewById<TextView>(androidx.appcompat.R.id.alertTitle)!!.text.toString())
        press(AlertDialog.BUTTON_POSITIVE)  // keep scanning
        assertFalse(activity.isFinishing)
        assertEquals(2, activity.processedPageUris.size)
        back(activity)
        press(AlertDialog.BUTTON_NEGATIVE)
        assertTrue(activity.isFinishing)
        assertEquals(0, File(ctx.cacheDir, "pro_scans").list().orEmpty().size)
    }

    @Test
    fun withoutPagesTheScannerJustCloses() {
        val activity = scanner().get()
        back(activity)
        assertNull(question())
        assertTrue(activity.isFinishing)
    }

    @Test
    fun scannedPagesOutliveAClosedApp() {
        val first = scanner()
        val pages = listOf(page(1), page(2))
        first.get().processedPageUris.addAll(pages)
        val state = saved(first)
        first.pause().stop().destroy()
        assertEquals(pages, scanner(state).get().processedPageUris.toList())
    }

    @Test
    fun aToolWhoseWorkWasLostSaysSo() {
        val activity = Robolectric.buildActivity(MainActivity::class.java).setup().get()
        activity.toolOutputChosen(null)
        assertNull(org.robolectric.shadows.ShadowToast.getTextOfLatestToast())
        activity.toolOutputChosen(Uri.fromFile(File(ctx.cacheDir, "new.pdf")))
        assertTrue(org.robolectric.shadows.ShadowToast.getTextOfLatestToast().contains("no PDF was made"))
    }

    @Test
    fun aChangedScreenDoesntRebuildTheseScreens() {
        val kept = listOf(
            ActivityInfo.CONFIG_ORIENTATION, ActivityInfo.CONFIG_SCREEN_SIZE, ActivityInfo.CONFIG_SMALLEST_SCREEN_SIZE,
            ActivityInfo.CONFIG_SCREEN_LAYOUT, ActivityInfo.CONFIG_UI_MODE, ActivityInfo.CONFIG_FONT_SCALE,
            ActivityInfo.CONFIG_DENSITY, ActivityInfo.CONFIG_KEYBOARD, ActivityInfo.CONFIG_LOCALE,
        ).fold(0) { a, b -> a or b }
        for (screen in listOf(OfflinePdfActivity::class.java, CameraScannerActivity::class.java)) {
            val info = ctx.packageManager.getActivityInfo(android.content.ComponentName(ctx, screen), 0)
            assertEquals(screen.simpleName, kept, info.configChanges and kept)
        }
    }
}

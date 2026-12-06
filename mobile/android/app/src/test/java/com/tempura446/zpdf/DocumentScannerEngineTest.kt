// Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE.
package com.tempura446.zpdf

import android.graphics.PointF
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config

@RunWith(RobolectricTestRunner::class)
@Config(sdk = [34])
class DocumentScannerEngineTest {

    @Test
    fun documentQuadGeometryAndValidation() {
        val valid = DocumentQuad(
            PointF(0.15f, 0.15f),
            PointF(0.85f, 0.15f),
            PointF(0.85f, 0.85f),
            PointF(0.15f, 0.85f),
        )
        assertTrue(valid.areaFraction() > 0.45f)
        assertTrue(valid.isConvexAndValid())

        val bowtie = DocumentQuad(
            PointF(0.15f, 0.15f),
            PointF(0.85f, 0.85f),
            PointF(0.85f, 0.15f),
            PointF(0.15f, 0.85f),
        )
        assertFalse(bowtie.isConvexAndValid())

        val smoothed = valid.smoothTowards(DocumentQuad.defaultInset(), 0.5f)
        assertTrue(valid.maxCornerDelta(smoothed) > 0f)
    }

    @Test
    fun detectQuadFindsBrightSheetOnDarkDeskAndRejectsBlankOrTinyFrames() {
        assertNull(DocumentScannerEngine.detectQuadFromLuma(ByteArray(100), 10, 10))

        val w = 240
        val h = 320
        val uniform = ByteArray(w * h) { 128.toByte() }
        assertNull(DocumentScannerEngine.detectQuadFromLuma(uniform, w, h))

        // Synthetic crisp bright page resting on dark wood desk
        val frame = ByteArray(w * h) { 28.toByte() }
        for (y in 40 until 280) {
            val rowOff = y * w
            for (x in 36 until 204) {
                frame[rowOff + x] = 232.toByte()
            }
        }
        val quad = DocumentScannerEngine.detectQuadFromLuma(frame, w, h, rotationDegrees = 0)
        assertNotNull(quad)
        assertTrue(quad!!.isConvexAndValid())
        assertTrue(quad.areaFraction() > 0.30f)
    }
}

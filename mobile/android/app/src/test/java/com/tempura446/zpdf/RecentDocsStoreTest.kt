// Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE.
package com.tempura446.zpdf

import android.content.Context
import androidx.test.core.app.ApplicationProvider
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config
import java.io.File

@RunWith(RobolectricTestRunner::class)
@Config(sdk = [34])
class RecentDocsStoreTest {

    @Test
    fun recordDedupFavoriteProgressCapAndClearAll() {
        val ctx: Context = ApplicationProvider.getApplicationContext()
        RecentDocsStore.clearAll(ctx)

        RecentDocsStore.recordOpen(ctx, "content://doc/1", "Doc One", "PDF", 2, 10)
        RecentDocsStore.toggleFavorite(ctx, "content://doc/1")
        RecentDocsStore.recordOpen(ctx, "content://doc/1", "Doc One Updated", "PDF", 5, 10)

        val list1 = RecentDocsStore.list(ctx)
        assertEquals(1, list1.size)
        assertTrue(list1[0].favorite)
        assertEquals(5, list1[0].currentPage)

        RecentDocsStore.updateProgress(ctx, "content://doc/1", 8, 10)
        assertEquals(8, RecentDocsStore.list(ctx)[0].currentPage)

        // Verify 60-item cap
        for (i in 2..70) {
            RecentDocsStore.recordOpen(ctx, "content://doc/$i", "Doc $i", "PDF", 0, 5)
        }
        assertEquals(60, RecentDocsStore.list(ctx).size)

        // Verify clearAll removes zpdf_thumbs without touching unrelated cache files
        val otherFile = File(ctx.cacheDir, "unrelated_file.tmp")
        otherFile.writeText("keep me")
        val thumb = RecentDocsStore.thumbFile(ctx, "content://doc/70")
        thumb.writeBytes(byteArrayOf(1, 2, 3))
        assertTrue(thumb.exists())

        RecentDocsStore.clearAll(ctx)
        assertTrue(RecentDocsStore.list(ctx).isEmpty())
        assertFalse(thumb.exists())
        assertTrue(otherFile.exists())
    }
}

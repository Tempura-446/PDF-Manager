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

class UpdateCheckerTest {

    @Test
    fun versionComparisonOrdering() {
        assertTrue(UpdateChecker.isNewerVersion("3.0.0", "2.9.7"))
        assertTrue(UpdateChecker.isNewerVersion("v2.10.0", "2.9.7"))
        assertTrue(UpdateChecker.isNewerVersion("2.9.8", "2.9.7"))
        assertTrue(UpdateChecker.isNewerVersion("2.9.7.1", "2.9.7"))
        assertFalse(UpdateChecker.isNewerVersion("2.9.7", "2.9.7"))
        assertFalse(UpdateChecker.isNewerVersion("2.9.6", "2.9.7"))
        assertFalse(UpdateChecker.isNewerVersion("1.99.0", "2.0.0"))
        assertTrue(UpdateChecker.isNewerVersion("3.0.0-rc1", "2.9.7"))
    }

    @Test
    fun trustedUpdateUrlAllowlist() {
        assertTrue(UpdateChecker.isTrustedUpdateUrl("https://github.com/Tempura-446/ZPDF-releases/releases/download/v3.0.0/ZPDF-3.0.0-android.apk"))
        assertTrue(UpdateChecker.isTrustedUpdateUrl("https://api.github.com/repos/Tempura-446/ZPDF-releases/releases/latest"))
        assertTrue(UpdateChecker.isTrustedUpdateUrl("https://objects.githubusercontent.com/github-production-release-asset/123.apk"))
        assertFalse(UpdateChecker.isTrustedUpdateUrl("http://github.com/Tempura-446/ZPDF-releases/releases/latest"))
        assertFalse(UpdateChecker.isTrustedUpdateUrl("https://evil.example.com/ZPDF.apk"))
        assertFalse(UpdateChecker.isTrustedUpdateUrl("https://github.com.evil.org/ZPDF.apk"))
        assertFalse(UpdateChecker.isTrustedUpdateUrl(""))
    }
}

@RunWith(RobolectricTestRunner::class)
@Config(sdk = [34])
class UpdateCheckerRoboTest {

    @Test
    fun preferencesDismissAndCacheWipe() {
        val ctx: Context = ApplicationProvider.getApplicationContext()
        UpdateChecker.setAutoCheckEnabled(ctx, false)
        assertFalse(UpdateChecker.isAutoCheckEnabled(ctx))
        UpdateChecker.setAutoCheckEnabled(ctx, true)
        assertTrue(UpdateChecker.isAutoCheckEnabled(ctx))

        UpdateChecker.dismissVersion(ctx, "9.9.9")
        assertTrue(UpdateChecker.isDismissed(ctx, "9.9.9"))
        assertFalse(UpdateChecker.isDismissed(ctx, "10.0.0"))

        val f = File(ctx.cacheDir, "dummy_update_test.bin")
        f.writeBytes(ByteArray(2048))
        assertTrue(UpdateChecker.computeCacheBytes(ctx) >= 2048L)
        UpdateChecker.clearAppCache(ctx)
        assertFalse(f.exists())
    }

    @Test(expected = SecurityException::class)
    fun downloadApkRejectsUntrustedHost() {
        val ctx: Context = ApplicationProvider.getApplicationContext()
        UpdateChecker.downloadApk(ctx, "https://untrusted.invalid/zpdf.apk", "3.0.0")
    }
}

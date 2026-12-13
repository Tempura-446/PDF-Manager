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
        assertTrue(UpdateChecker.isTrustedUpdateUrl("https://github.com./Tempura-446/ZPDF-releases/releases/latest"))
        assertTrue(UpdateChecker.isTrustedUpdateUrl("https://api.github.com/repos/Tempura-446/ZPDF-releases/releases/latest"))
        assertTrue(UpdateChecker.isTrustedUpdateUrl("https://objects.githubusercontent.com/github-production-release-asset/123.apk"))
        assertTrue(UpdateChecker.isTrustedUpdateUrl("https://objects-origin.githubusercontent.com/github-production-release-asset/123.apk"))
        assertTrue(UpdateChecker.isTrustedUpdateUrl("https://github-releases.githubusercontent.com/123/ZPDF-3.1.2-android.apk"))
        assertFalse(UpdateChecker.isTrustedUpdateUrl("http://github.com/Tempura-446/ZPDF-releases/releases/latest"))
        assertFalse(UpdateChecker.isTrustedUpdateUrl("https://evil.example.com/ZPDF.apk"))
        assertFalse(UpdateChecker.isTrustedUpdateUrl("https://github.com.evil.org/ZPDF.apk"))
        assertFalse(UpdateChecker.isTrustedUpdateUrl(""))
    }

    @Test
    fun parseReleasesHtmlExtractsApkChecksumAndSig() {
        val html = """
            <div>
              <a href="https://evil.example.com/Tempura-446/ZPDF-releases/releases/download/v9.9.9/evil.apk">evil</a>
              <a href="/Tempura-446/ZPDF-releases/releases/download/v9.9.9/ZPDF-9.9.9-android.apk">apk</a>
              <a href="/Tempura-446/ZPDF-releases/releases/download/v9.9.9/ZPDF-9.9.9-android.apk.sha256">sha</a>
              <a href="https://github.com/Tempura-446/ZPDF-releases/releases/download/v9.9.9/ZPDF-9.9.9-android.apk.sig">sig</a>
            </div>
        """.trimIndent()
        val info = UpdateChecker.parseReleasesHtmlForLatest(
            cur = "3.1.2",
            tag = "v9.9.9",
            expandedHtml = html,
            releasePageUrl = "https://github.com/Tempura-446/ZPDF-releases/releases/tag/v9.9.9",
        )!!
        assertEquals("9.9.9", info.latestVersion)
        assertTrue(info.isUpdateAvailable)
        assertEquals("https://github.com/Tempura-446/ZPDF-releases/releases/download/v9.9.9/ZPDF-9.9.9-android.apk", info.apkDownloadUrl)
        assertEquals("https://github.com/Tempura-446/ZPDF-releases/releases/download/v9.9.9/ZPDF-9.9.9-android.apk.sha256", info.apkSha256Url)
        assertEquals("https://github.com/Tempura-446/ZPDF-releases/releases/download/v9.9.9/ZPDF-9.9.9-android.apk.sig", info.apkSigUrl)
    }
    @Test
    fun ed25519Rfc8032VectorsAndZpdfEnvelope() {
        // RFC 8032 Section 7.1 Test Vector 1 (empty message)
        val pk1 = hexToBytes("d75a980182b10ab7d54bfed3c964073a0ee172f3daa62325af021a68f707511a")
        val sig1 = hexToBytes(
            "e5564300c360ac729086e2cc806e828a84877f1eb8e5d974d873e06522490155" +
                "5fb8821590a33bacc61e39701cf9b46bd25bf5f0595bbe24655141438e7a100b"
        )
        assertTrue(Ed25519Verifier.verifyRaw(pk1, ByteArray(0), sig1))
        assertFalse(Ed25519Verifier.verifyRaw(pk1, byteArrayOf(0x00), sig1))

        // Tampered signature byte must fail
        val badSig = sig1.copyOf()
        badSig[0] = (badSig[0].toInt() xor 0x01).toByte()
        assertFalse(Ed25519Verifier.verifyRaw(pk1, ByteArray(0), badSig))

        // RFC 8032 Section 7.1 Test Vector 2 (1-byte message 0x72)
        val pk2 = hexToBytes("3d4017c3e843895a92b70aa74d1b7ebc9c982ccf2ec4968cc0cd55f12af4660c")
        val sig2 = hexToBytes(
            "92a009a9f0d4cab8720e820b5f642540a2b27b5416503f8fb3762223ebdb69da" +
                "085ac1e43e15996e458f3613d0f11d8c387b2eaeb4302aeeb00d291612bb0c00"
        )
        assertTrue(Ed25519Verifier.verifyRaw(pk2, byteArrayOf(0x72), sig2))
        assertFalse(Ed25519Verifier.verifyRaw(pk1, byteArrayOf(0x72), sig2))

        // Non-canonical S == L must be rejected (malleability check)
        val nonCanonical = sig1.copyOf()
        val lLe = hexToBytes("edd3f55c1a631258d69cf7a2def9de1400000000000000000000000000000010")
        System.arraycopy(lLe, 0, nonCanonical, 32, 32)
        assertFalse(Ed25519Verifier.verifyRaw(pk1, ByteArray(0), nonCanonical))

        // Cross-language SPKI PEM + zpdf-ed25519-v1 checksum verification (signed by Python relsign.py)
        val crossPubPem = "-----BEGIN PUBLIC KEY-----\n" +
            "MCowBQYDK2VwAyEA11qYAYKxCrfVS/7TyWQHOg7hcvPapiMlrwIaaPcHURo=\n" +
            "-----END PUBLIC KEY-----"
        assertTrue(Ed25519Verifier.parsePublicKeyPem(crossPubPem).contentEquals(pk1))

        val shaBytes = (
            "0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef  " +
                "ZPDF-3.1.1-android.apk\n"
            ).toByteArray(Charsets.US_ASCII)
        val validSigText = "${Ed25519Verifier.SIGNATURE_HEADER}\n" +
            "2VsRz1DWXl5lkKtt2CFACCQpJmrBB48b3LaEvZ9EIu1ObUgZtfvLAVBOvDQE/g1Q+5hbgl0OAZlf5XVfPv73Ag==\n"
        Ed25519Verifier.verifyChecksumSignature(shaBytes, validSigText, crossPubPem)

        var failed = false
        try {
            Ed25519Verifier.verifyChecksumSignature(byteArrayOf(1, 2, 3), validSigText, crossPubPem)
        } catch (_: SecurityException) {
            failed = true
        }
        assertTrue(failed)
    }

    @Test
    fun embeddedReleasePublicKeyIsValidEd25519() {
        assertTrue(UpdateChecker.RELEASE_PUBLIC_KEY_PEM.isNotBlank())
        assertEquals(32, Ed25519Verifier.parsePublicKeyPem(UpdateChecker.RELEASE_PUBLIC_KEY_PEM).size)
    }

    private fun hexToBytes(hex: String): ByteArray {
        val out = ByteArray(hex.length / 2)
        for (i in out.indices) {
            out[i] = hex.substring(i * 2, i * 2 + 2).toInt(16).toByte()
        }
        return out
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

    @Test(expected = SecurityException::class)
    fun downloadApkRejectsMissingPublicKeyWhenSignatureRequired() {
        val ctx: Context = ApplicationProvider.getApplicationContext()
        UpdateChecker.downloadApk(
            context = ctx,
            downloadUrl = "https://github.com/Tempura-446/ZPDF-releases/releases/download/v3.1.1/ZPDF-3.1.1-android.apk",
            version = "3.1.1",
            expectedSha256Url = null,
            expectedSigUrl = null,
            publicKeyPem = "",
            requireSignature = true,
        )
    }
}

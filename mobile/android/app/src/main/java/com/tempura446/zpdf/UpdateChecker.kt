// Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE.
package com.tempura446.zpdf

import android.content.Context
import android.os.Build
import org.json.JSONObject
import java.io.File
import java.net.HttpURLConnection
import java.net.URL
import java.security.MessageDigest

data class UpdateInfo(
    val currentVersion: String,
    val latestVersion: String,
    val isUpdateAvailable: Boolean,
    val apkDownloadUrl: String?,
    val releasePageUrl: String,
    val releaseNotes: String,
    val apkSha256Url: String? = null,
    val apkSigUrl: String? = null,
)

/**
 * Privacy-respecting GitHub Releases update checker & storage cache utility for ZPDF Android.
 * Queries only https://api.github.com/repos/Tempura-446/ZPDF-releases/releases/latest (no telemetry).
 */
object UpdateChecker {
    private const val RELEASES_API = "https://api.github.com/repos/Tempura-446/ZPDF-releases/releases/latest"
    const val RELEASES_WEB_URL = "https://github.com/Tempura-446/ZPDF-releases/releases"
    // Populated alongside pdfmanager/relsign.py::RELEASE_PUBLIC_KEY by `packaging/release.py --keygen`.
    const val RELEASE_PUBLIC_KEY_PEM: String = """-----BEGIN PUBLIC KEY-----
MCowBQYDK2VwAyEADucndvgRx6FnazRBtqyFGVQZD8adDJwDWnFKEkZImmw=
-----END PUBLIC KEY-----"""
    private val TRUSTED_UPDATE_HOSTS = setOf(
        "api.github.com",
        "github.com",
        "objects.githubusercontent.com",
        "release-assets.githubusercontent.com",
    )
    private const val PREFS_NAME = "zpdf_updater_prefs"
    private const val KEY_LAST_CHECK_MS = "last_check_ms"
    private const val KEY_AUTO_CHECK = "auto_check"
    private const val KEY_DISMISSED_TAG = "dismissed_tag"
    private const val CHECK_INTERVAL_MS = 24L * 60L * 60L * 1000L

    fun isTrustedUpdateUrl(rawUrl: String?): Boolean {
        if (rawUrl.isNullOrBlank()) return false
        return try {
            val u = URL(rawUrl.trim())
            u.protocol.equals("https", ignoreCase = true) &&
                u.host.lowercase() in TRUSTED_UPDATE_HOSTS
        } catch (_: Exception) {
            false
        }
    }

    private fun prefs(context: Context) =
        context.applicationContext.getSharedPreferences(PREFS_NAME, Context.MODE_PRIVATE)

    fun isAutoCheckEnabled(context: Context): Boolean =
        prefs(context).getBoolean(KEY_AUTO_CHECK, true)

    fun setAutoCheckEnabled(context: Context, enabled: Boolean) {
        prefs(context).edit().putBoolean(KEY_AUTO_CHECK, enabled).apply()
    }

    fun dismissVersion(context: Context, version: String) {
        prefs(context).edit().putString(KEY_DISMISSED_TAG, version).apply()
    }

    fun isDismissed(context: Context, version: String): Boolean =
        prefs(context).getString(KEY_DISMISSED_TAG, null) == version

    fun shouldAutoCheckNow(context: Context): Boolean {
        if (!isAutoCheckEnabled(context)) return false
        val last = prefs(context).getLong(KEY_LAST_CHECK_MS, 0L)
        return (System.currentTimeMillis() - last) >= CHECK_INTERVAL_MS
    }

    fun currentVersionName(context: Context): String {
        return try {
            val pm = context.packageManager
            val info = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
                pm.getPackageInfo(context.packageName, android.content.pm.PackageManager.PackageInfoFlags.of(0))
            } else {
                @Suppress("DEPRECATION")
                pm.getPackageInfo(context.packageName, 0)
            }
            info.versionName ?: "1.8.0"
        } catch (_: Exception) {
            "1.8.0"
        }
    }

    /**
     * Returns true if [latest] is strictly newer than [current] (e.g. "1.9.0" > "1.8.0").
     */
    fun isNewerVersion(latest: String, current: String): Boolean {
        val a = latest.trim().removePrefix("v").split(".").map { it.takeWhile { c -> c.isDigit() }.toIntOrNull() ?: 0 }
        val b = current.trim().removePrefix("v").split(".").map { it.takeWhile { c -> c.isDigit() }.toIntOrNull() ?: 0 }
        val n = maxOf(a.size, b.size)
        for (i in 0 until n) {
            val av = a.getOrElse(i) { 0 }
            val bv = b.getOrElse(i) { 0 }
            if (av != bv) return av > bv
        }
        return false
    }

    /**
     * Synchronously check GitHub Releases for a newer Android APK (call from background thread).
     */
    fun checkLatest(context: Context): UpdateInfo? {
        val cur = currentVersionName(context)
        val conn = (URL(RELEASES_API).openConnection() as HttpURLConnection).apply {
            connectTimeout = 4000
            readTimeout = 4000
            requestMethod = "GET"
            setRequestProperty("Accept", "application/vnd.github+json")
            setRequestProperty("User-Agent", "ZPDF-Android/$cur")
        }
        return try {
            if (conn.responseCode !in 200..299) return null
            val body = conn.inputStream.bufferedReader(Charsets.UTF_8).use { it.readText() }
            val json = JSONObject(body)
            val tag = json.optString("tag_name", "").trim()
            if (tag.isEmpty()) return null
            val latestClean = tag.removePrefix("v")
            val htmlUrl = json.optString("html_url", RELEASES_WEB_URL).let {
                if (isTrustedUpdateUrl(it)) it else RELEASES_WEB_URL
            }
            val notes = json.optString("body", "").trim()
            var apkName: String? = null
            var apkUrl: String? = null
            var apkShaUrl: String? = null
            var apkSigUrl: String? = null
            val assets = json.optJSONArray("assets")
            if (assets != null) {
                for (i in 0 until assets.length()) {
                    val a = assets.optJSONObject(i) ?: continue
                    val name = a.optString("name", "")
                    val dl = a.optString("browser_download_url", "").takeIf { isTrustedUpdateUrl(it) }
                    if (dl != null && name.endsWith(".apk", ignoreCase = true) && apkUrl == null) {
                        apkName = name
                        apkUrl = dl
                    }
                }
                if (apkName != null) {
                    val expectedShaName = "$apkName.sha256"
                    val expectedSigName = "$apkName.sig"
                    for (i in 0 until assets.length()) {
                        val a = assets.optJSONObject(i) ?: continue
                        val name = a.optString("name", "")
                        val dl = a.optString("browser_download_url", "").takeIf { isTrustedUpdateUrl(it) } ?: continue
                        if (name.equals(expectedShaName, ignoreCase = true) && apkShaUrl == null) {
                            apkShaUrl = dl
                        } else if (name.equals(expectedSigName, ignoreCase = true) && apkSigUrl == null) {
                            apkSigUrl = dl
                        }
                    }
                }
            }
            prefs(context).edit().putLong(KEY_LAST_CHECK_MS, System.currentTimeMillis()).apply()
            UpdateInfo(
                currentVersion = cur,
                latestVersion = latestClean,
                isUpdateAvailable = isNewerVersion(latestClean, cur),
                apkDownloadUrl = apkUrl,
                releasePageUrl = htmlUrl,
                releaseNotes = notes,
                apkSha256Url = apkShaUrl,
                apkSigUrl = apkSigUrl,
            )
        } catch (_: Exception) {
            null
        } finally {
            conn.disconnect()
        }
    }

    private fun openTrustedGet(context: Context, initialUrl: String): HttpURLConnection {
        var currentUrl = initialUrl.trim()
        var redirects = 0
        while (true) {
            if (!isTrustedUpdateUrl(currentUrl)) {
                throw SecurityException("Refusing untrusted update URL")
            }
            val c = (URL(currentUrl).openConnection() as HttpURLConnection).apply {
                connectTimeout = 10_000
                readTimeout = 30_000
                instanceFollowRedirects = false
                requestMethod = "GET"
                setRequestProperty("User-Agent", "ZPDF-Android/${currentVersionName(context)}")
            }
            val code = try {
                c.responseCode
            } catch (e: Exception) {
                c.disconnect()
                throw e
            }
            if (code in 301..303 || code == 307 || code == 308) {
                val loc = c.getHeaderField("Location")
                c.disconnect()
                if (loc.isNullOrBlank() || redirects >= 6) {
                    throw IllegalStateException("Too many redirects while downloading update")
                }
                currentUrl = URL(URL(currentUrl), loc).toString()
                redirects++
                continue
            }
            if (code !in 200..299) {
                c.disconnect()
                throw IllegalStateException("Download failed (HTTP $code)")
            }
            return c
        }
    }

    private fun fetchSha256Asset(context: Context, sha256Url: String): Pair<String, ByteArray> {
        val conn = openTrustedGet(context, sha256Url)
        try {
            val rawBytes = conn.inputStream.use { it.readBytes() }
            val text = rawBytes.toString(Charsets.UTF_8)
            val match = Regex("\\b([0-9a-fA-F]{64})\\b").find(text)
                ?: throw SecurityException("Invalid SHA-256 checksum file format")
            return match.groupValues[1].lowercase() to rawBytes
        } finally {
            conn.disconnect()
        }
    }

    private fun fetchSignatureText(context: Context, sigUrl: String): String {
        val conn = openTrustedGet(context, sigUrl)
        try {
            return conn.inputStream.bufferedReader(Charsets.UTF_8).use { it.readText() }
        } finally {
            conn.disconnect()
        }
    }

    /**
     * Download the release APK into app cache (`cacheDir/updates/`) with strict HTTPS +
     * GitHub host allowlist on all redirects, cryptographic SHA-256 verification, and
     * Ed25519 signature verification (when [publicKeyPem] or [requireSignature] is active).
     * Call from a background thread.
     */
    fun downloadApk(
        context: Context,
        downloadUrl: String,
        version: String,
        expectedSha256Url: String? = null,
        expectedSigUrl: String? = null,
        publicKeyPem: String = RELEASE_PUBLIC_KEY_PEM,
        requireSignature: Boolean = false,
        onProgress: ((Int) -> Unit)? = null,
    ): File {
        if (!isTrustedUpdateUrl(downloadUrl)) {
            throw SecurityException("Refusing untrusted APK download URL")
        }
        val verifySig = publicKeyPem.isNotBlank() || requireSignature
        if (verifySig && publicKeyPem.isBlank()) {
            throw SecurityException("No release Ed25519 public key configured; refusing unsigned APK")
        }
        val shaAsset = expectedSha256Url?.takeIf { it.isNotBlank() }?.let {
            fetchSha256Asset(context, it)
        }
        val sigText = if (verifySig) {
            if (shaAsset == null || expectedSigUrl.isNullOrBlank()) {
                throw SecurityException("Release signature is missing; refusing unsigned APK")
            }
            fetchSignatureText(context, expectedSigUrl)
        } else {
            null
        }
        if (verifySig && shaAsset != null && sigText != null) {
            Ed25519Verifier.verifyChecksumSignature(shaAsset.second, sigText, publicKeyPem)
        }

        val updatesDir = File(context.applicationContext.cacheDir, "updates").apply { mkdirs() }
        updatesDir.listFiles()?.forEach { old ->
            try { old.delete() } catch (_: Exception) {}
        }
        val safeVer = version.replace(Regex("[^A-Za-z0-9._-]"), "_")
        val partFile = File(updatesDir, "ZPDF-$safeVer-android.apk.part")
        val finalFile = File(updatesDir, "ZPDF-$safeVer-android.apk")

        var conn: HttpURLConnection? = null
        try {
            val activeConn = openTrustedGet(context, downloadUrl).also { conn = it }
            val totalBytes = activeConn.contentLengthLong
            var downloaded = 0L
            var lastPct = -1
            val digest = MessageDigest.getInstance("SHA-256")
            activeConn.inputStream.use { input ->
                partFile.outputStream().use { out ->
                    val buf = ByteArray(16 * 1024)
                    while (true) {
                        val n = input.read(buf)
                        if (n <= 0) break
                        out.write(buf, 0, n)
                        digest.update(buf, 0, n)
                        downloaded += n
                        if (totalBytes > 0L) {
                            val pct = ((downloaded * 100L) / totalBytes).toInt().coerceIn(0, 100)
                            if (pct != lastPct) {
                                lastPct = pct
                                onProgress?.invoke(pct)
                            }
                        }
                    }
                    out.flush()
                }
            }
            val actualLen = partFile.length()
            if (actualLen < 100_000L) {
                partFile.delete()
                throw IllegalStateException("Downloaded APK is unexpectedly small ($actualLen bytes)")
            }
            if (shaAsset != null) {
                val actualHash = digest.digest().joinToString("") { "%02x".format(it) }
                if (!actualHash.equals(shaAsset.first, ignoreCase = true)) {
                    partFile.delete()
                    throw SecurityException("APK SHA-256 verification failed")
                }
            }
            if (finalFile.exists()) finalFile.delete()
            if (!partFile.renameTo(finalFile)) {
                partFile.copyTo(finalFile, overwrite = true)
                partFile.delete()
            }
            return finalFile
        } finally {
            conn?.disconnect()
        }
    }

    fun computeCacheBytes(context: Context): Long {
        fun dirSize(f: File?): Long {
            if (f == null || !f.exists()) return 0L
            if (f.isFile) return f.length()
            return f.listFiles()?.sumOf { dirSize(it) } ?: 0L
        }
        val thumbs = File(context.applicationContext.filesDir, "zpdf_thumbs")
        return dirSize(context.cacheDir) + dirSize(thumbs)
    }

    fun clearAppCache(context: Context) {
        fun deleteChildren(dir: File?) {
            dir?.listFiles()?.forEach { child ->
                if (child.isDirectory) deleteChildren(child)
                try { child.delete() } catch (_: Exception) {}
            }
        }
        deleteChildren(context.cacheDir)
        deleteChildren(File(context.applicationContext.filesDir, "zpdf_thumbs"))
    }
}

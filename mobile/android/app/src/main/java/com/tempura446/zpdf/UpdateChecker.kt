// Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE.
package com.tempura446.zpdf

import android.content.Context
import android.os.Build
import org.json.JSONObject
import java.io.File
import java.net.HttpURLConnection
import java.net.URL

data class UpdateInfo(
    val currentVersion: String,
    val latestVersion: String,
    val isUpdateAvailable: Boolean,
    val apkDownloadUrl: String?,
    val releasePageUrl: String,
    val releaseNotes: String,
)

/**
 * Privacy-respecting GitHub Releases update checker & storage cache utility for ZPDF Android.
 * Queries only https://api.github.com/repos/Tempura-446/ZPDF-releases/releases/latest (no telemetry).
 */
object UpdateChecker {
    private const val RELEASES_API = "https://api.github.com/repos/Tempura-446/ZPDF-releases/releases/latest"
    const val RELEASES_WEB_URL = "https://github.com/Tempura-446/ZPDF-releases/releases"
    private const val PREFS_NAME = "zpdf_updater_prefs"
    private const val KEY_LAST_CHECK_MS = "last_check_ms"
    private const val KEY_AUTO_CHECK = "auto_check"
    private const val KEY_DISMISSED_TAG = "dismissed_tag"
    private const val CHECK_INTERVAL_MS = 24L * 60L * 60L * 1000L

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
            val htmlUrl = json.optString("html_url", RELEASES_WEB_URL)
            val notes = json.optString("body", "").trim()
            var apkUrl: String? = null
            val assets = json.optJSONArray("assets")
            if (assets != null) {
                for (i in 0 until assets.length()) {
                    val a = assets.optJSONObject(i) ?: continue
                    val name = a.optString("name", "")
                    if (name.endsWith(".apk", ignoreCase = true)) {
                        apkUrl = a.optString("browser_download_url", "").takeIf { it.isNotBlank() }
                        break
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
            )
        } catch (_: Exception) {
            null
        } finally {
            conn.disconnect()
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

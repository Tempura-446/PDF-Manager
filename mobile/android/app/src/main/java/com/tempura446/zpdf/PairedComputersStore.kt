// Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE.
package com.tempura446.zpdf

import android.content.Context
import android.net.Uri
import org.json.JSONArray
import org.json.JSONObject
import java.net.URLDecoder
import java.util.UUID

data class PairedComputer(
    val id: String,
    val name: String,
    val url: String,
    val lastConnectedMs: Long,
) {
    val displayHost: String
        get() = CompanionSync.parseBaseAndToken(url).first
            .removePrefix("http://")
            .removePrefix("https://")
}

/**
 * Multi-computer LAN pairing registry for ZPDF Android.
 *
 * Allows pairing an unlimited number of ZPDF Desktop computers (Home PC, Work Laptop, Mac, Linux),
 * switching the active target PC in one tap, renaming, and forgetting individual PCs.
 * Automatically migrates legacy single-PC `server_url` preferences on first read.
 */
object PairedComputersStore {
    private const val KEY_COMPUTERS_JSON = "paired_computers_json_v1"
    private const val KEY_ACTIVE_ID = "paired_active_computer_id_v1"

    private fun prefs(context: Context) =
        context.applicationContext.getSharedPreferences(MainActivity.COMPANION_PREFS_NAME, Context.MODE_PRIVATE)

    /**
     * Return true only for loopback, RFC-1918 private LAN IPs, link-local IPs,
     * or valid `.local` mDNS hostnames. Rejects public internet domains and IPs.
     */
    fun isPrivateLanHost(rawHost: String?): Boolean {
        val host = (rawHost ?: "").trim().removePrefix("[").removeSuffix("]").lowercase()
        if (host.isEmpty() || host.any { it.isWhitespace() }) return false
        if (host == "127.0.0.1" || host == "localhost" || host == "::1" || host == "10.0.2.2") return true
        if (host.endsWith(".local") && host.length > 6 && !host.contains("..")) {
            val labels = host.removeSuffix(".local").split(".")
            if (labels.all { it.isNotEmpty() && it.matches(Regex("[a-z0-9-]+")) }) return true
        }
        // IPv6 ULA (fc00::/7) or link-local (fe80::/10)
        if (host.contains(":")) {
            return host.startsWith("fc") || host.startsWith("fd") || host.startsWith("fe80:")
        }
        val parts = host.split(".")
        if (parts.size != 4) return false
        val octets = parts.map { it.toIntOrNull() ?: return false }
        if (octets.any { it !in 0..255 }) return false
        return octets[0] == 10 ||
            (octets[0] == 192 && octets[1] == 168) ||
            (octets[0] == 172 && octets[1] in 16..31) ||
            (octets[0] == 169 && octets[1] == 254)
    }

    /**
     * Return true if two URLs share the exact same scheme, lowercased host, and effective port.
     */
    fun isSameOrigin(urlA: String?, urlB: String?): Boolean {
        if (urlA.isNullOrBlank() || urlB.isNullOrBlank()) return false
        return try {
            val a = Uri.parse(urlA.trim())
            val b = Uri.parse(urlB.trim())
            val sa = (a.scheme ?: "").lowercase()
            val sb = (b.scheme ?: "").lowercase()
            if (sa != sb || (sa != "http" && sa != "https")) return false
            val ha = (a.host ?: "").lowercase()
            val hb = (b.host ?: "").lowercase()
            if (ha.isEmpty() || ha != hb) return false
            val pa = if (a.port > 0) a.port else if (sa == "https") 443 else 80
            val pb = if (b.port > 0) b.port else if (sb == "https") 443 else 80
            pa == pb
        } catch (_: Exception) {
            false
        }
    }

    /**
     * Parse any ZPDF Desktop QR code or pairing link into `(normalizedUrl, suggestedName)`:
     * - `http://192.168.1.10:8765/mobile-drop#token=abc&name=Work-PC`
     * - `http://192.168.1.10:8765/#token=abc`
     * - `zpdf://pair?url=http://192.168.1.10:8765/#token=abc&name=MacBook`
     * Rejects non-private / public internet hosts so pairing links cannot exfiltrate PDFs.
     */
    fun parsePairingPayload(raw: String): Pair<String, String>? {
        val trimmed = raw.trim()
        if (trimmed.isEmpty()) return null

        var targetUrl = trimmed
        var extractedName = ""

        if (trimmed.startsWith("zpdf://", ignoreCase = true)) {
            val uri = try { Uri.parse(trimmed) } catch (_: Exception) { null } ?: return null
            val u = uri.getQueryParameter("url")?.trim().orEmpty()
            if (u.isEmpty()) return null
            val outerFrag = uri.fragment?.trim().orEmpty()
            targetUrl = if (outerFrag.isNotEmpty() && !u.contains('#')) "$u#$outerFrag" else u
            extractedName = uri.getQueryParameter("name")?.trim().orEmpty()
        }

        if (!targetUrl.startsWith("http://", ignoreCase = true) &&
            !targetUrl.startsWith("https://", ignoreCase = true)
        ) {
            return null
        }

        val hashIdx = targetUrl.indexOf('#')
        val beforeHash = if (hashIdx >= 0) targetUrl.substring(0, hashIdx) else targetUrl
        val frag = if (hashIdx >= 0) targetUrl.substring(hashIdx + 1) else ""

        val parsedTarget = try { Uri.parse(beforeHash) } catch (_: Exception) { null } ?: return null
        if (!isPrivateLanHost(parsedTarget.host)) return null

        var token = ""
        if (frag.isNotEmpty()) {
            for (part in frag.split("&")) {
                when {
                    part.startsWith("token=") -> token = part.removePrefix("token=").trim()
                    part.startsWith("name=") && extractedName.isEmpty() -> {
                        val enc = part.removePrefix("name=").trim()
                        extractedName = try {
                            URLDecoder.decode(enc, "UTF-8").trim()
                        } catch (_: Exception) {
                            enc
                        }
                    }
                }
            }
        }

        // Normalize `/mobile-drop` to root `/` so API calls & Web Companion both work cleanly
        val cleanBase = beforeHash
            .removeSuffix("/")
            .removeSuffix("/mobile-drop")
            .trimEnd('/')
        if (cleanBase.isEmpty()) return null

        val normalizedUrl = if (token.isNotEmpty()) "$cleanBase/#token=$token" else "$cleanBase/"
        val fallbackName = cleanBase.removePrefix("http://").removePrefix("https://")
        val finalName = extractedName.ifBlank { fallbackName }
        return Pair(normalizedUrl, finalName)
    }

    private fun loadRaw(context: Context): MutableList<PairedComputer> {
        val p = prefs(context)
        val raw = p.getString(KEY_COMPUTERS_JSON, null)
        val list = ArrayList<PairedComputer>()
        if (!raw.isNullOrBlank()) {
            try {
                val arr = JSONArray(raw)
                for (i in 0 until arr.length()) {
                    val o = arr.optJSONObject(i) ?: continue
                    val id = o.optString("id", "").ifBlank { UUID.randomUUID().toString() }
                    val url = o.optString("url", "").trim()
                    val name = o.optString("name", "").trim()
                    val last = o.optLong("last_connected_ms", 0L)
                    if (url.isNotEmpty()) {
                        list.add(
                            PairedComputer(
                                id = id,
                                name = name.ifBlank {
                                    CompanionSync.parseBaseAndToken(url).first
                                        .removePrefix("http://")
                                        .removePrefix("https://")
                                },
                                url = url,
                                lastConnectedMs = last,
                            )
                        )
                    }
                }
            } catch (_: Exception) {
            }
        }

        // One-time migration from legacy single server_url preference
        if (list.isEmpty()) {
            val legacy = (p.getString(MainActivity.KEY_SERVER_URL, null)
                ?: p.getString("server_url", null))?.trim()
            if (!legacy.isNullOrBlank() && legacy != "http://10.0.2.2:8765/") {
                val parsed = parsePairingPayload(legacy)
                if (parsed != null) {
                    val normUrl = parsed.first
                    val normName = parsed.second ?: CompanionSync.parseBaseAndToken(normUrl).first
                    val migrated = PairedComputer(
                        id = UUID.randomUUID().toString(),
                        name = normName,
                        url = normUrl,
                        lastConnectedMs = System.currentTimeMillis(),
                    )
                    list.add(migrated)
                    saveRaw(context, list, migrated.id)
                }
            }
        }
        return list
    }

    private fun saveRaw(context: Context, list: List<PairedComputer>, activeId: String?) {
        val arr = JSONArray()
        for (c in list) {
            arr.put(
                JSONObject()
                    .put("id", c.id)
                    .put("name", c.name)
                    .put("url", c.url)
                    .put("last_connected_ms", c.lastConnectedMs)
            )
        }
        val activeObj = list.firstOrNull { it.id == activeId } ?: list.firstOrNull()
        val ed = prefs(context).edit()
            .putString(KEY_COMPUTERS_JSON, arr.toString())
        if (activeObj != null) {
            ed.putString(KEY_ACTIVE_ID, activeObj.id)
            ed.putString("server_url", activeObj.url)
            ed.putString(MainActivity.KEY_SERVER_URL, activeObj.url)
        } else {
            ed.remove(KEY_ACTIVE_ID)
            ed.remove("server_url")
            ed.remove(MainActivity.KEY_SERVER_URL)
        }
        ed.apply()
    }

    @Synchronized
    fun list(context: Context): List<PairedComputer> =
        loadRaw(context).sortedByDescending { it.lastConnectedMs }

    @Synchronized
    fun getActive(context: Context): PairedComputer? {
        val all = loadRaw(context)
        if (all.isEmpty()) return null
        val activeId = prefs(context).getString(KEY_ACTIVE_ID, null)
        return all.firstOrNull { it.id == activeId } ?: all.maxByOrNull { it.lastConnectedMs }
    }

    /**
     * Add a new computer or update an existing one matching the same `host:port` (keeps unlimited PCs).
     * Automatically sets it as the active computer.
     */
    @Synchronized
    fun upsert(context: Context, rawUrl: String, customName: String? = null): PairedComputer {
        val parsed = requireNotNull(parsePairingPayload(rawUrl)) {
            "Only private LAN ZPDF desktop URLs are allowed"
        }
        val normUrl = parsed.first
        val suggestedName = customName?.trim()?.takeIf { it.isNotEmpty() }
            ?: parsed.second
            ?: CompanionSync.parseBaseAndToken(normUrl).first.removePrefix("http://").removePrefix("https://")
        val targetBase = CompanionSync.parseBaseAndToken(normUrl).first.lowercase()

        val all = loadRaw(context)
        val now = System.currentTimeMillis()
        val idx = all.indexOfFirst {
            CompanionSync.parseBaseAndToken(it.url).first.lowercase() == targetBase
        }
        val saved = if (idx >= 0) {
            val prev = all[idx]
            val keepName = if (!customName.isNullOrBlank()) customName.trim()
            else if (prev.name.isNotBlank() && prev.name != prev.displayHost) prev.name
            else suggestedName
            prev.copy(name = keepName, url = normUrl, lastConnectedMs = now).also { all[idx] = it }
        } else {
            PairedComputer(
                id = UUID.randomUUID().toString(),
                name = suggestedName,
                url = normUrl,
                lastConnectedMs = now,
            ).also { all.add(it) }
        }
        saveRaw(context, all, saved.id)
        return saved
    }

    @Synchronized
    fun setActive(context: Context, id: String): PairedComputer? {
        val all = loadRaw(context)
        val idx = all.indexOfFirst { it.id == id }
        if (idx < 0) return null
        val updated = all[idx].copy(lastConnectedMs = System.currentTimeMillis())
        all[idx] = updated
        saveRaw(context, all, updated.id)
        return updated
    }

    @Synchronized
    fun rename(context: Context, id: String, newName: String) {
        val clean = newName.trim()
        if (clean.isEmpty()) return
        val all = loadRaw(context)
        val idx = all.indexOfFirst { it.id == id }
        if (idx < 0) return
        all[idx] = all[idx].copy(name = clean)
        val activeId = prefs(context).getString(KEY_ACTIVE_ID, null)
        saveRaw(context, all, activeId)
    }

    @Synchronized
    fun remove(context: Context, id: String) {
        val all = loadRaw(context)
        all.removeAll { it.id == id }
        val activeId = prefs(context).getString(KEY_ACTIVE_ID, null)
        val nextActive = if (activeId == id) all.maxByOrNull { it.lastConnectedMs }?.id else activeId
        saveRaw(context, all, nextActive)
    }
}

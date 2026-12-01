// Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE.
package com.tempura446.zpdf

import android.content.Context
import org.json.JSONArray
import org.json.JSONObject

/**
 * Reusable vector signature stored locally on-device as normalized [0..1] strokes.
 */
data class SavedSignature(
    val id: String,
    val name: String,
    val strokes: List<List<Pair<Float, Float>>>, // each stroke is a list of (xNorm, yNorm) in [0..1]
)

/**
 * 100% local, private Saved Signatures Library (SharedPreferences JSON).
 * Draw your signature once and stamp it onto any PDF with a single tap.
 */
object SignatureStore {
    private const val PREFS = "zpdf_saved_signatures"
    private const val KEY_LIST = "signatures_json"
    private const val MAX_SIGNATURES = 12

    fun list(context: Context): List<SavedSignature> {
        val raw = context.getSharedPreferences(PREFS, Context.MODE_PRIVATE).getString(KEY_LIST, null)
            ?: return emptyList()
        return try {
            val arr = JSONArray(raw)
            val out = ArrayList<SavedSignature>(arr.length())
            for (i in 0 until arr.length()) {
                val o = arr.optJSONObject(i) ?: continue
                val id = o.optString("id", "")
                val name = o.optString("name", "Signature")
                val sArr = o.optJSONArray("strokes") ?: continue
                val strokes = ArrayList<List<Pair<Float, Float>>>(sArr.length())
                for (j in 0 until sArr.length()) {
                    val pArr = sArr.optJSONArray(j) ?: continue
                    val pts = ArrayList<Pair<Float, Float>>(pArr.length())
                    for (k in 0 until pArr.length()) {
                        val pt = pArr.optJSONArray(k) ?: continue
                        if (pt.length() >= 2) {
                            pts.add(pt.optDouble(0, 0.0).toFloat() to pt.optDouble(1, 0.0).toFloat())
                        }
                    }
                    if (pts.size >= 2) strokes.add(pts)
                }
                if (id.isNotBlank() && strokes.isNotEmpty()) {
                    out.add(SavedSignature(id, name, strokes))
                }
            }
            out
        } catch (_: Exception) {
            emptyList()
        }
    }

    fun save(context: Context, name: String, rawStrokes: List<List<Pair<Float, Float>>>): SavedSignature? {
        val normalized = normalizeBoundingBox(rawStrokes)
        if (normalized.isEmpty()) return null
        val sig = SavedSignature(
            id = "sig_${System.currentTimeMillis()}",
            name = name.trim().ifBlank { "My Signature" },
            strokes = normalized,
        )
        val existing = list(context).toMutableList()
        existing.add(0, sig)
        persist(context, existing.take(MAX_SIGNATURES))
        return sig
    }

    fun delete(context: Context, id: String) {
        val remaining = list(context).filterNot { it.id == id }
        persist(context, remaining)
    }

    private fun normalizeBoundingBox(strokes: List<List<Pair<Float, Float>>>): List<List<Pair<Float, Float>>> {
        var minX = Float.MAX_VALUE
        var minY = Float.MAX_VALUE
        var maxX = Float.MIN_VALUE
        var maxY = Float.MIN_VALUE
        for (s in strokes) {
            for ((x, y) in s) {
                if (x < minX) minX = x
                if (y < minY) minY = y
                if (x > maxX) maxX = x
                if (y > maxY) maxY = y
            }
        }
        val w = (maxX - minX).coerceAtLeast(1e-4f)
        val h = (maxY - minY).coerceAtLeast(1e-4f)
        return strokes.filter { it.size >= 2 }.map { s ->
            s.map { (x, y) -> ((x - minX) / w) to ((y - minY) / h) }
        }
    }

    private fun persist(context: Context, items: List<SavedSignature>) {
        val arr = JSONArray()
        for (sig in items) {
            val sArr = JSONArray()
            for (stroke in sig.strokes) {
                val pArr = JSONArray()
                for ((x, y) in stroke) {
                    pArr.put(JSONArray().put(x.toDouble()).put(y.toDouble()))
                }
                sArr.put(pArr)
            }
            arr.put(
                JSONObject()
                    .put("id", sig.id)
                    .put("name", sig.name)
                    .put("strokes", sArr)
            )
        }
        context.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
            .edit()
            .putString(KEY_LIST, arr.toString())
            .apply()
    }
}

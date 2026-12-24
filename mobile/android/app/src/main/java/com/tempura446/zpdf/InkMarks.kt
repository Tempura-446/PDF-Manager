// Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE.
package com.tempura446.zpdf

import org.json.JSONArray
import org.json.JSONException
import org.json.JSONObject

/** All marks not yet saved in the PDF, by page, to keep them while the app is away. */
internal data class InkMarks(
    val strokes: Map<Int, List<InkStroke>>,
    val stamps: Map<Int, List<TextStamp>>,
    val notes: Map<Int, List<StickyNote>>,
    val redactions: Map<Int, List<RedactionBox>>,
) {
    fun toJson(): String = JSONObject()
        .put("strokes", pages(strokes) { s ->
            val points = JSONArray()
            for ((x, y) in s.points) points.put(x.toDouble()).put(y.toDouble())
            JSONObject().put("points", points).put("color", s.colorInt).put("width", s.widthNorm.toDouble())
                .put("highlighter", s.isHighlighter)
        })
        .put("stamps", pages(stamps) { s ->
            at(s.xNorm, s.yNorm).put("text", s.text).put("color", s.colorInt).put("size", s.fontSizeNorm.toDouble())
        })
        .put("notes", pages(notes) { n -> at(n.xNorm, n.yNorm).put("text", n.text) })
        .put("redactions", pages(redactions) { r ->
            at(r.leftNorm, r.topNorm).put("right", r.rightNorm.toDouble()).put("bottom", r.bottomNorm.toDouble())
        })
        .toString()

    private fun at(x: Float, y: Float) = JSONObject().put("x", x.toDouble()).put("y", y.toDouble())

    private fun <T> pages(all: Map<Int, List<T>>, write: (T) -> JSONObject) = JSONObject().apply {
        for ((page, items) in all) put(page.toString(), JSONArray(items.map(write)))
    }

    companion object {
        /** The marks written by [toJson], or null when [text] isn't that. */
        fun fromJson(text: String): InkMarks? = try {
            val o = JSONObject(text)
            InkMarks(
                strokes = pages(o.getJSONObject("strokes")) { s ->
                    val p = s.getJSONArray("points")
                    InkStroke(
                        (0 until p.length() / 2).map { p.number(it * 2) to p.number(it * 2 + 1) },
                        s.getInt("color"), s.number("width"), s.getBoolean("highlighter"),
                    )
                },
                stamps = pages(o.getJSONObject("stamps")) { s ->
                    TextStamp(s.number("x"), s.number("y"), s.getString("text"), s.getInt("color"), s.number("size"))
                },
                notes = pages(o.getJSONObject("notes")) { n -> StickyNote(n.number("x"), n.number("y"), n.getString("text")) },
                redactions = pages(o.getJSONObject("redactions")) { r ->
                    RedactionBox(r.number("x"), r.number("y"), r.number("right"), r.number("bottom"))
                },
            )
        } catch (_: JSONException) {
            null
        }

        private fun JSONObject.number(name: String) = getDouble(name).toFloat()

        private fun JSONArray.number(i: Int) = getDouble(i).toFloat()

        private fun <T> pages(o: JSONObject, read: (JSONObject) -> T): Map<Int, List<T>> {
            val all = LinkedHashMap<Int, List<T>>()
            for (key in o.keys()) {
                val items = o.getJSONArray(key)
                all[key.toIntOrNull() ?: continue] = (0 until items.length()).map { read(items.getJSONObject(it)) }
            }
            return all
        }
    }
}

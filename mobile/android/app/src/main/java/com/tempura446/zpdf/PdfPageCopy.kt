// Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE.
package com.tempura446.zpdf

import com.tom_roush.pdfbox.cos.COSArray
import com.tom_roush.pdfbox.cos.COSBase
import com.tom_roush.pdfbox.cos.COSDictionary
import com.tom_roush.pdfbox.cos.COSName
import com.tom_roush.pdfbox.cos.COSStream
import com.tom_roush.pdfbox.pdmodel.PDDocument
import com.tom_roush.pdfbox.pdmodel.PDPage
import com.tom_roush.pdfbox.pdmodel.encryption.AccessPermission
import com.tom_roush.pdfbox.pdmodel.encryption.InvalidPasswordException
import com.tom_roush.pdfbox.pdmodel.encryption.StandardProtectionPolicy
import java.io.File
import java.io.InputStream
import java.security.SecureRandom
import java.util.Collections
import java.util.IdentityHashMap

private fun <T : Any> identitySet(): MutableSet<T> = Collections.newSetFromMap(IdentityHashMap<T, Boolean>())

/**
 * Copies some pages of [src] into the new PDF [dst] so that nothing of the
 * other pages comes along.
 *
 * PDFBox's own `importPage` copies one page, but a note, a link, a form field
 * or a reading path on it still points to its old page or to other pages, and
 * through those the *whole* old document is written into the new file: a
 * deleted or blacked-out page could still be read there. It also leaves out
 * fonts and pictures a page inherits from the page tree.
 *
 * Add the pages, then [finish] before saving. [src] is changed: don't save it.
 */
internal class PdfPageCopy(private val src: PDDocument, private val dst: PDDocument) {
    private val oldPages = identitySet<COSDictionary>().apply { for (page in src.pages) add(page.cosObject) }
    private val newFor = IdentityHashMap<COSDictionary, COSDictionary>()  // an old page, and what takes its place
    private val newPages = ArrayList<COSDictionary>()
    private val ours = identitySet<COSBase>()  // (the same, to look up)
    private val trimmed = identitySet<COSStream>()

    /** Copy page [index] of the old PDF to the end of the new one. */
    fun add(index: Int): PDPage {
        val old = src.getPage(index)
        val page = dst.importPage(old)
        val dict = page.cosObject
        val notes = old.cosObject.getDictionaryObject(COSName.ANNOTS) as? COSArray
        old.resources?.let { dict.setItem(COSName.RESOURCES, onlyUsed(it.cosObject, old.contents, notes)) }
        notes?.let { annotations ->
            val copies = COSArray()
            for (i in 0 until annotations.size()) {
                val annotation = annotations.getObject(i) as? COSDictionary ?: continue
                copies.add(standingAlone(COSDictionary(annotation)).apply { setItem(COSName.P, dict) })
            }
            dict.setItem(COSName.ANNOTS, copies)
        }
        // Reading paths and the structure tree lead to other pages, and aren't copied.
        dict.removeItem(COSName.B)
        dict.removeItem(COSName.STRUCT_PARENTS)
        return take(old, page)
    }

    /** Let [page], new and already in the new PDF, take the place of page [index]. */
    fun replace(index: Int, page: PDPage): PDPage = take(src.getPage(index), page)

    private fun take(old: PDPage, page: PDPage): PDPage {
        if (old.cosObject !in newFor) newFor[old.cosObject] = page.cosObject
        newPages.add(page.cosObject)
        ours.add(page.cosObject)
        return page
    }

    /** Tie the copies to each other and cut them loose from the old document. */
    fun finish() {
        val seen = identitySet<COSBase>().apply { addAll(newPages) }
        val waiting = ArrayDeque<COSBase>(newPages)
        while (waiting.isNotEmpty()) {
            when (val at = waiting.removeLast()) {
                is COSDictionary -> {
                    if (at is COSStream) trim(at)
                    for (key in at.keySet().toList()) {
                        if (key == COSName.PARENT && at in ours) continue
                        val value = at.getDictionaryObject(key) ?: continue
                        val now = kept(value)
                        if (now == null) at.removeItem(key) else if (now !== value) at.setItem(key, now)
                        if (now != null && (now is COSDictionary || now is COSArray) && seen.add(now)) waiting.add(now)
                    }
                }
                is COSArray -> for (i in at.size() - 1 downTo 0) {
                    val value = at.getObject(i) ?: continue
                    val now = kept(value)
                    if (now == null) at.remove(i) else if (now !== value) at.set(i, now)
                    if (now != null && (now is COSDictionary || now is COSArray) && seen.add(now)) waiting.add(now)
                }
            }
        }
        for (page in newPages) dropDeadLinks(page)
        makeSure()
    }

    /** [value] as it may stay in the new PDF, or null when it leads to what was left out. */
    private fun kept(value: COSBase): COSBase? {
        if (value is COSArray && value.size() > 0) {
            // A place in the document: a page, and where on it.
            val first = value.getObject(0)
            if (first is COSDictionary && isOldPage(first) && first !in newFor) return null
        }
        if (value !is COSDictionary) return value
        if (isOldPage(value)) return newFor[value]
        val type = value.getDictionaryObject(COSName.TYPE)
        return if (type == COSName.PAGES || type == COSName.CATALOG) null else value
    }

    private fun isOldPage(dict: COSDictionary) =
        dict in oldPages || (dict.getDictionaryObject(COSName.TYPE) == COSName.PAGE && dict !in ours)

    /**
     * A form field's box with what it has from the field above it, and without
     * that field: it also has the boxes on other pages, with what's filled in there.
     */
    private fun standingAlone(annotation: COSDictionary): COSDictionary {
        if (annotation.getDictionaryObject(COSName.SUBTYPE) != COSName.WIDGET) return annotation
        val names = ArrayList<String>()
        val seen = identitySet<COSDictionary>()
        var at: COSDictionary? = annotation
        while (at != null && seen.add(at)) {
            at.getString(COSName.T)?.let { names.add(0, it) }
            for (key in INHERITED) {
                if (!annotation.containsKey(key)) at.getItem(key)?.let { annotation.setItem(key, it) }
            }
            at = at.getDictionaryObject(COSName.PARENT) as? COSDictionary
        }
        if (names.isNotEmpty()) annotation.setString(COSName.T, names.joinToString("."))
        annotation.removeItem(COSName.PARENT)
        return annotation
    }

    private fun trim(stream: COSStream) {
        val drawn = stream.getDictionaryObject(COSName.SUBTYPE) == COSName.FORM || stream.containsKey(PATTERN_TYPE)
        val own = stream.getDictionaryObject(COSName.RESOURCES) as? COSDictionary ?: return
        if (drawn && trimmed.add(stream)) stream.setItem(COSName.RESOURCES, onlyUsed(own, stream.createInputStream()))
    }

    /**
     * [resources] with only the fonts, pictures and so on that [content] and
     * the page's [notes] name. Many PDFs have one list for all pages: with it,
     * every picture of the pages left out would come along.
     */
    private fun onlyUsed(resources: COSDictionary, content: InputStream?, notes: COSArray? = null): COSDictionary {
        fun listed(kind: COSName, name: String): COSDictionary? =
            (resources.getDictionaryObject(kind) as? COSDictionary)?.getDictionaryObject(COSName.getPDFName(name)) as? COSDictionary

        val used = HashSet<String>()
        val followed = HashSet<String>()
        val ahead = ArrayDeque<COSBase?>()
        content?.use { namesIn(it, used) }
        for (i in 0 until (notes?.size() ?: 0)) {
            val looks = (notes?.getObject(i) as? COSDictionary)?.getDictionaryObject(COSName.AP) as? COSDictionary ?: continue
            for (key in looks.keySet()) {
                val look = looks.getDictionaryObject(key)
                if (look is COSStream) ahead.add(look)
                else if (look is COSDictionary) for (state in look.keySet()) ahead.add(look.getDictionaryObject(state))
            }
        }
        while (true) {
            // Forms, patterns, soft masks and drawn letters without a list of their own use the page's.
            while (ahead.isNotEmpty()) {
                val stream = ahead.removeLast() as? COSStream ?: continue
                if (stream.containsKey(COSName.RESOURCES) || stream.getDictionaryObject(COSName.SUBTYPE) == COSName.IMAGE) continue
                stream.createInputStream().use { namesIn(it, used) }
            }
            val name = used.firstOrNull { it !in followed } ?: break
            followed.add(name)
            ahead.add(listed(COSName.XOBJECT, name))
            ahead.add(listed(COSName.PATTERN, name))
            ahead.add((listed(COSName.EXT_G_STATE, name)?.getDictionaryObject(COSName.SMASK) as? COSDictionary)?.getDictionaryObject(COSName.G))
            val font = listed(COSName.FONT, name)
            if (font != null && !font.containsKey(COSName.RESOURCES)) {
                val letters = font.getDictionaryObject(CHAR_PROCS) as? COSDictionary
                for (letter in letters?.keySet().orEmpty()) ahead.add(letters?.getDictionaryObject(letter))
            }
        }
        return COSDictionary(resources).apply {
            for (kind in NAMED) {
                val all = getDictionaryObject(kind) as? COSDictionary ?: continue
                val some = COSDictionary()
                for (key in all.keySet()) if (key.name in used) some.setItem(key, all.getItem(key))
                setItem(kind, some)
            }
        }
    }

    /** A link to a page that was left out goes with it. */
    private fun dropDeadLinks(page: COSDictionary) {
        val annotations = page.getDictionaryObject(COSName.ANNOTS) as? COSArray ?: return
        for (i in annotations.size() - 1 downTo 0) {
            val link = annotations.getObject(i) as? COSDictionary ?: continue
            if (link.getDictionaryObject(COSName.SUBTYPE) != LINK) continue
            val action = link.getDictionaryObject(COSName.A) as? COSDictionary
            val leadsNowhere = action != null && action.getDictionaryObject(COSName.S) == GO_TO && !action.containsKey(COSName.D)
            if (leadsNowhere) link.removeItem(COSName.A)
            if (!link.containsKey(COSName.A) && !link.containsKey(COSName.DEST)) annotations.remove(i)
        }
    }

    /** Go through all that will be written: nothing of the old pages may be in it. */
    private fun makeSure() {
        val gone = identitySet<COSBase>()
        for (page in oldPages) {
            gone.add(page)
            when (val content = page.getDictionaryObject(COSName.CONTENTS)) {
                is COSStream -> gone.add(content)
                is COSArray -> for (i in 0 until content.size()) content.getObject(i)?.let { gone.add(it) }
            }
        }
        val seen = identitySet<COSBase>()
        val waiting = ArrayDeque<COSBase>().apply { add(dst.documentCatalog.cosObject) }
        while (waiting.isNotEmpty()) {
            val at = waiting.removeLast()
            check(at !in gone) { "The pages taken out couldn't be removed completely, so nothing was saved." }
            val inside = when (at) {
                is COSDictionary -> at.keySet().mapNotNull { at.getDictionaryObject(it) }
                is COSArray -> (0 until at.size()).mapNotNull { at.getObject(it) }
                else -> emptyList()
            }
            for (value in inside) if ((value is COSDictionary || value is COSArray) && seen.add(value)) waiting.add(value)
        }
    }

    companion object {
        private val PATTERN_TYPE = COSName.getPDFName("PatternType")
        private val CHAR_PROCS = COSName.getPDFName("CharProcs")
        private val LINK = COSName.getPDFName("Link")
        private val GO_TO = COSName.getPDFName("GoTo")
        private val INHERITED = listOf(COSName.FT, COSName.FF, COSName.V, COSName.DV, COSName.DA, COSName.Q, COSName.OPT, COSName.MAX_LEN)
        private val NAMED = listOf(
            COSName.XOBJECT, COSName.PATTERN, COSName.EXT_G_STATE, COSName.PROPERTIES, COSName.FONT, COSName.SHADING,
        )

        private fun ends(c: Int) = c <= 32 || c.toChar() in "()<>[]{}/%"

        private val CODE = Regex("#([0-9A-Fa-f]{2})")

        /** Every name ("/Im1") in drawing instructions. One too many (in a text) does no harm. */
        internal fun namesIn(content: InputStream, into: MutableSet<String>) {
            val input = content.buffered(1 shl 16)
            var c = input.read()
            while (c >= 0) {
                val starts = c == '/'.code
                c = input.read()
                if (!starts) continue
                val name = StringBuilder()
                while (c >= 0 && !ends(c)) {
                    name.append(c.toChar())
                    c = input.read()
                }
                val plain = CODE.replace(name) { it.groupValues[1].toInt(16).toChar().toString() }
                into.add(plain)
                into.add(String(plain.toByteArray(Charsets.ISO_8859_1), Charsets.UTF_8))
            }
        }
    }
}

/**
 * How a PDF is protected, to save a changed copy the same way: the same
 * password to open it, and the same limits on printing, copying and changes.
 */
internal class PdfProtection private constructor(
    private val user: String,
    private val owner: String,
    private val limits: AccessPermission,
) {
    /** Protect [doc] when it's saved (with AES-256, whatever it was before). */
    fun applyTo(doc: PDDocument) {
        doc.protect(StandardProtectionPolicy(owner, user, limits).apply { encryptionKeyLength = 256 })
    }

    companion object {
        /** The protection of [doc], read from [file] with [password]; null when it has none. */
        fun of(doc: PDDocument, file: File, password: String?): PdfProtection? {
            if (!doc.isEncrypted) return null
            val typed = password.orEmpty()
            val limits = AccessPermission(doc.encryption.permissions)
            val limited = !limits.isOwnerPermission
            val free = typed.isEmpty() || opensWithoutPassword(file)
            // With the limits still on, the password that sets them isn't known. A new
            // random one guards them, as unknown as the old one was.
            val knowsOwner = typed.isNotEmpty() && (free || !limited || doc.currentAccessPermission.isOwnerPermission)
            return PdfProtection(if (free) "" else typed, if (knowsOwner) typed else random(), limits)
        }

        private fun opensWithoutPassword(file: File): Boolean = try {
            PDDocument.load(file).use { true }
        } catch (_: InvalidPasswordException) {
            false
        }

        private fun random(): String {
            val bytes = ByteArray(18).also { SecureRandom().nextBytes(it) }
            return bytes.joinToString("") { "%02x".format(it) }
        }
    }
}

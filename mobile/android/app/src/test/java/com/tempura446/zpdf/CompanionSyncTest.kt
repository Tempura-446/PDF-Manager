// Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE.
package com.tempura446.zpdf

import android.content.Context
import androidx.test.core.app.ApplicationProvider
import com.sun.net.httpserver.HttpServer
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config
import java.net.InetSocketAddress

class CompanionSyncTest {

    @Test
    fun parseBaseAndTokenExtractsFragmentToken() {
        val p1 = CompanionSync.parseBaseAndToken("http://192.168.1.12:8765///#token=secret123&x=1")
        assertEquals("http://192.168.1.12:8765", p1.first)
        assertEquals("secret123", p1.second)

        val p2 = CompanionSync.parseBaseAndToken("http://192.168.1.12:8765")
        assertEquals("http://192.168.1.12:8765", p2.first)
        assertEquals("", p2.second)
    }
}

@RunWith(RobolectricTestRunner::class)
@Config(sdk = [34])
class CompanionSyncRoboTest {

    @Test
    fun fetchDesktopFilesSupportsLibraryAndFilesFallback() {
        var seenToken: String? = null
        val server = HttpServer.create(InetSocketAddress("127.0.0.1", 0), 0)
        server.createContext("/api/companion/library") { ex ->
            seenToken = ex.requestHeaders.getFirst("X-Pdfm-Token")
            val body = """{"files":[{"id":"tab1","name":"Manual.pdf","size_bytes":1024,"source":"open"}]}""".toByteArray()
            ex.sendResponseHeaders(200, body.size.toLong())
            ex.responseBody.use { it.write(body) }
        }
        server.start()
        try {
            val base = "http://127.0.0.1:${server.address.port}/#token=tok99"
            val files = CompanionSync.fetchDesktopFiles(base)
            assertEquals("tok99", seenToken)
            assertEquals(1, files.size)
            assertEquals("Manual.pdf", files[0].name)
            assertEquals("tab1", files[0].id)
            assertEquals(1024L, files[0].sizeBytes)
        } finally {
            server.stop(0)
        }

        // Now verify 404 fallback to /api/companion/files
        val fallbackServer = HttpServer.create(InetSocketAddress("127.0.0.1", 0), 0)
        fallbackServer.createContext("/api/companion/library") { ex ->
            ex.sendResponseHeaders(404, 0)
            ex.responseBody.close()
        }
        fallbackServer.createContext("/api/companion/files") { ex ->
            val body = """{"files":[{"id":"tab2","name":"Notes.pdf","size_bytes":2048}]}""".toByteArray()
            ex.sendResponseHeaders(200, body.size.toLong())
            ex.responseBody.use { it.write(body) }
        }
        fallbackServer.start()
        try {
            val base = "http://127.0.0.1:${fallbackServer.address.port}"
            val files = CompanionSync.fetchDesktopFiles(base)
            assertEquals(1, files.size)
            assertEquals("Notes.pdf", files[0].name)
            assertEquals(2048L, files[0].sizeBytes)
        } finally {
            fallbackServer.stop(0)
        }
    }

    @Test
    fun autoBeamScansPreferencePersists() {
        val ctx: Context = ApplicationProvider.getApplicationContext()
        CompanionSync.setAutoBeamScansEnabled(ctx, true)
        assertTrue(CompanionSync.isAutoBeamScansEnabled(ctx))
        CompanionSync.setAutoBeamScansEnabled(ctx, false)
        assertFalse(CompanionSync.isAutoBeamScansEnabled(ctx))
    }
}

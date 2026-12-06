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
import java.io.BufferedReader
import java.io.Closeable
import java.io.InputStreamReader
import java.net.InetAddress
import java.net.ServerSocket
import java.util.concurrent.atomic.AtomicReference

private class TinyHttpServer(
    private val handler: (path: String, headers: Map<String, String>) -> Pair<Int, String>,
) : Closeable {
    private val socket = ServerSocket(0, 8, InetAddress.getByName("127.0.0.1"))
    val port: Int get() = socket.localPort

    @Volatile
    private var running = true

    private val worker = Thread({
        while (running && !socket.isClosed) {
            val client = try {
                socket.accept()
            } catch (_: Exception) {
                break
            }
            try {
                client.use { conn ->
                    val reader = BufferedReader(InputStreamReader(conn.getInputStream(), Charsets.ISO_8859_1))
                    val reqLine = reader.readLine() ?: return@use
                    val rawTarget = reqLine.split(" ").getOrNull(1) ?: "/"
                    val path = rawTarget.substringBefore('?')
                    val headers = HashMap<String, String>()
                    while (true) {
                        val line = reader.readLine() ?: break
                        if (line.isEmpty()) break
                        val colon = line.indexOf(':')
                        if (colon > 0) {
                            headers[line.substring(0, colon).trim().lowercase()] =
                                line.substring(colon + 1).trim()
                        }
                    }
                    val (status, bodyText) = handler(path, headers)
                    val body = bodyText.toByteArray(Charsets.UTF_8)
                    val reason = if (status == 200) "OK" else if (status == 404) "Not Found" else "Error"
                    val head = (
                        "HTTP/1.1 $status $reason\r\n" +
                            "Content-Type: application/json; charset=utf-8\r\n" +
                            "Content-Length: ${body.size}\r\n" +
                            "Connection: close\r\n\r\n"
                        ).toByteArray(Charsets.ISO_8859_1)
                    conn.getOutputStream().apply {
                        write(head)
                        if (body.isNotEmpty()) write(body)
                        flush()
                    }
                }
            } catch (_: Exception) {
                // Ignore client disconnect on shutdown
            }
        }
    }, "tiny-http-test").apply {
        isDaemon = true
        start()
    }

    override fun close() {
        running = false
        try {
            socket.close()
        } catch (_: Exception) {
        }
        worker.interrupt()
    }
}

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
        val seenToken = AtomicReference<String?>(null)
        TinyHttpServer { path, headers ->
            if (path == "/api/companion/library") {
                seenToken.set(headers["x-pdfm-token"])
                200 to """{"files":[{"id":"tab1","name":"Manual.pdf","size_bytes":1024,"source":"open"}]}"""
            } else {
                404 to "{}"
            }
        }.use { server ->
            val base = "http://127.0.0.1:${server.port}/#token=tok99"
            val files = CompanionSync.fetchDesktopFiles(base)
            assertEquals("tok99", seenToken.get())
            assertEquals(1, files.size)
            assertEquals("Manual.pdf", files[0].name)
            assertEquals("tab1", files[0].id)
            assertEquals(1024L, files[0].sizeBytes)
        }

        // Now verify 404 fallback to /api/companion/files
        TinyHttpServer { path, _ ->
            when (path) {
                "/api/companion/library" -> 404 to "{}"
                "/api/companion/files" ->
                    200 to """{"files":[{"id":"tab2","name":"Notes.pdf","size_bytes":2048}]}"""
                else -> 404 to "{}"
            }
        }.use { fallbackServer ->
            val base = "http://127.0.0.1:${fallbackServer.port}"
            val files = CompanionSync.fetchDesktopFiles(base)
            assertEquals(1, files.size)
            assertEquals("Notes.pdf", files[0].name)
            assertEquals(2048L, files[0].sizeBytes)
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

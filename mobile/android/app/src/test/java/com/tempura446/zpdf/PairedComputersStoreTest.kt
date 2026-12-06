// Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE.
package com.tempura446.zpdf

import android.content.Context
import androidx.test.core.app.ApplicationProvider
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config

class PairedComputersStoreTest {

    @Test
    fun privateLanHostValidation() {
        assertTrue(PairedComputersStore.isPrivateLanHost("127.0.0.1"))
        assertTrue(PairedComputersStore.isPrivateLanHost("localhost"))
        assertTrue(PairedComputersStore.isPrivateLanHost("10.0.0.5"))
        assertTrue(PairedComputersStore.isPrivateLanHost("192.168.1.42"))
        assertTrue(PairedComputersStore.isPrivateLanHost("172.16.0.1"))
        assertTrue(PairedComputersStore.isPrivateLanHost("172.31.255.254"))
        assertTrue(PairedComputersStore.isPrivateLanHost("169.254.10.2"))
        assertTrue(PairedComputersStore.isPrivateLanHost("desktop.local"))
        assertTrue(PairedComputersStore.isPrivateLanHost("::1"))
        assertTrue(PairedComputersStore.isPrivateLanHost("[::1]"))
        assertTrue(PairedComputersStore.isPrivateLanHost("fd12:3456:789a::1"))

        assertFalse(PairedComputersStore.isPrivateLanHost("172.15.255.254"))
        assertFalse(PairedComputersStore.isPrivateLanHost("172.32.0.1"))
        assertFalse(PairedComputersStore.isPrivateLanHost("8.8.8.8"))
        assertFalse(PairedComputersStore.isPrivateLanHost("example.com"))
        assertFalse(PairedComputersStore.isPrivateLanHost("192.168.1.999"))
        assertFalse(PairedComputersStore.isPrivateLanHost("bad host"))
        assertFalse(PairedComputersStore.isPrivateLanHost(""))
    }
}

@RunWith(RobolectricTestRunner::class)
@Config(sdk = [34])
class PairedComputersStoreRoboTest {

    @Test
    fun sameOriginAndPairingPayloadAndCrud() {
        assertTrue(PairedComputersStore.isSameOrigin("http://192.168.1.10:80/foo", "http://192.168.1.10/bar"))
        assertTrue(PairedComputersStore.isSameOrigin("https://desktop.local:443/a", "https://DESKTOP.LOCAL/b"))
        assertFalse(PairedComputersStore.isSameOrigin("http://192.168.1.10:8765/", "https://192.168.1.10:8765/"))
        assertFalse(PairedComputersStore.isSameOrigin("http://192.168.1.10:8765/", "http://192.168.1.11:8765/"))

        val parsed = PairedComputersStore.parsePairingPayload("zpdf://pair?url=http%3A%2F%2F192.168.1.25%3A8765%2F%23token%3Dabc&name=Workstation")
        assertNotNull(parsed)
        assertEquals("http://192.168.1.25:8765/#token=abc", parsed!!.first)
        assertEquals("Workstation", parsed.second)

        assertNull(PairedComputersStore.parsePairingPayload("http://8.8.8.8:8765/"))

        val ctx: Context = ApplicationProvider.getApplicationContext()
        val pc1 = PairedComputersStore.upsert(ctx, "http://192.168.1.25:8765/#token=abc", "Desk1")
        val pc2 = PairedComputersStore.upsert(ctx, "http://192.168.1.30:8765/#token=xyz", "Desk2")
        assertEquals(2, PairedComputersStore.list(ctx).size)
        assertEquals(pc2.id, PairedComputersStore.getActive(ctx)?.id)

        PairedComputersStore.setActive(ctx, pc1.id)
        assertEquals(pc1.id, PairedComputersStore.getActive(ctx)?.id)

        PairedComputersStore.rename(ctx, pc1.id, "Home Studio")
        assertEquals("Home Studio", PairedComputersStore.getActive(ctx)?.name)

        PairedComputersStore.remove(ctx, pc1.id)
        assertEquals(1, PairedComputersStore.list(ctx).size)
        assertEquals(pc2.id, PairedComputersStore.getActive(ctx)?.id)
    }
}

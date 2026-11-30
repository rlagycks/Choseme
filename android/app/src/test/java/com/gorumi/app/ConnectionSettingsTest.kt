package com.gorumi.app

import org.junit.Assert.assertEquals
import org.junit.Assert.assertThrows
import org.junit.Test

class ConnectionSettingsTest {
    @Test fun normalizesLocalConnection() {
        val value = validateConnection(" http://10.0.2.2:18080 ", " local-test-token ", true)
        assertEquals("http://10.0.2.2:18080/", value.baseUrl)
        assertEquals("local-test-token", value.token)
    }
    @Test fun releaseRejectsCleartext() {
        assertThrows(IllegalArgumentException::class.java) {
            validateConnection("http://localhost:18080", "token", false)
        }
        assertEquals("https://example.com/", validateConnection("https://example.com", "token", false).baseUrl)
    }
    @Test fun validateBaseUrlEnforcesHttpsInReleaseAndAllowsHttpInDebug() {
        assertEquals("https://api.gorumi.example/", validateBaseUrl(" https://api.gorumi.example ", allowCleartext = false))
        assertEquals("http://10.0.2.2:18080/", validateBaseUrl("http://10.0.2.2:18080/", allowCleartext = true))
        assertThrows(IllegalArgumentException::class.java) {
            validateBaseUrl("http://10.0.2.2:18080", allowCleartext = false)
        }
        assertThrows(IllegalArgumentException::class.java) {
            validateBaseUrl("https://user:pass@api.gorumi.example", allowCleartext = false)
        }
    }
    @Test fun rejectsAmbiguousOrUnsafeConnectionInputs() {
        listOf("file:///tmp/config", "https://user:password@example.com", "https://example.com?token=x", "https://example.com#fragment", "https://", "http://localhost:70000").forEach { url ->
            assertThrows(url, IllegalArgumentException::class.java) { validateConnection(url, "token", true) }
        }
        listOf("", "  ", "token\nheader", "token\rheader", "token with spaces").forEach { token ->
            assertThrows(IllegalArgumentException::class.java) { validateConnection("http://localhost", token, true) }
        }
    }
    @Test fun rejectsPortZeroBeforePersistingAConnectionThatCannotBeOpened() {
        assertThrows(IllegalArgumentException::class.java) {
            validateConnection("http://localhost:0", "token", true)
        }
    }
}

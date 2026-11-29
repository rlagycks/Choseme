package com.gorumi.app

import androidx.test.platform.app.InstrumentationRegistry
import com.gorumi.core.SessionSnapshot
import kotlinx.coroutines.runBlocking
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test
import java.io.File
import java.util.UUID

class AndroidSessionStoreTest {
    private fun temporaryFile() = File(InstrumentationRegistry.getInstrumentation().targetContext.cacheDir, "session-test-${UUID.randomUUID()}.json")

    @Test fun snapshotSurvivesStoreRecreation() = runBlocking {
        val file = temporaryFile()
        try {
            val snapshot = SessionSnapshot(draft = "입력 중인 후보")
            AndroidSessionStore(file).save(snapshot)
            assertEquals(snapshot, AndroidSessionStore(file).load())
        } finally { file.delete() }
    }

    @Test fun missingStorageIsFreshButCorruptStorageIsNotSilentlyReset() = runBlocking {
        val file = temporaryFile()
        try {
            assertEquals(SessionSnapshot(), AndroidSessionStore(file).load())
            file.writeText("broken unfinished request")
            val failure = runCatching { AndroidSessionStore(file).load() }.exceptionOrNull()
            assertTrue(failure != null)
            assertEquals("broken unfinished request", file.readText())
        } finally { file.delete() }
    }

    @Test fun differentServerOrTokenHasIsolatedSessionFile() {
        val first = sessionNamespace(ConnectionSettings("http://localhost/", "one"))
        assertTrue(first != sessionNamespace(ConnectionSettings("http://localhost/", "two")))
        assertTrue(first != sessionNamespace(ConnectionSettings("http://10.0.2.2/", "one")))
        assertEquals(first, sessionNamespace(ConnectionSettings("http://localhost/", "one")))
        assertEquals(64, first.length)
    }
}

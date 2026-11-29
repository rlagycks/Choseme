package com.gorumi.app

import android.util.AtomicFile
import com.gorumi.core.SessionSnapshot
import com.gorumi.core.SessionStore
import java.io.File
import java.security.MessageDigest
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.coroutines.withContext
import kotlinx.serialization.encodeToString
import kotlinx.serialization.json.Json

class AndroidSessionStore(file: File) : SessionStore {
    private val file = AtomicFile(file)
    private val lock = Mutex()
    private val json = Json { ignoreUnknownKeys = true; encodeDefaults = true }

    override suspend fun load(): SessionSnapshot = withContext(Dispatchers.IO) {
        lock.withLock {
            if (!file.baseFile.exists() && !File(file.baseFile.path + ".bak").exists()) SessionSnapshot()
            else json.decodeFromString<SessionSnapshot>(file.openRead().bufferedReader().use { it.readText() })
        }
    }

    override suspend fun save(snapshot: SessionSnapshot) = withContext(Dispatchers.IO) {
        lock.withLock {
            file.baseFile.parentFile?.mkdirs()
            val bytes = json.encodeToString(snapshot).toByteArray(Charsets.UTF_8)
            val stream = file.startWrite()
            try {
                stream.write(bytes)
                file.finishWrite(stream)
            } catch (error: Throwable) {
                file.failWrite(stream)
                throw error
            }
        }
    }
}

fun sessionNamespace(settings: ConnectionSettings): String = MessageDigest.getInstance("SHA-256")
    .digest("${settings.baseUrl}\n${settings.token}".toByteArray(Charsets.UTF_8))
    .joinToString("") { "%02x".format(it) }

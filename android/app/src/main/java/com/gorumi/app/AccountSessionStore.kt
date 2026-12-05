package com.gorumi.app

import android.content.Context
import android.security.keystore.KeyGenParameterSpec
import android.security.keystore.KeyProperties
import android.util.AtomicFile
import com.gorumi.app.ui.OnboardingUi
import com.gorumi.core.AuthSession
import java.io.File
import java.io.FileOutputStream
import java.nio.file.AtomicMoveNotSupportedException
import java.nio.file.Files
import java.nio.file.StandardCopyOption
import java.security.GeneralSecurityException
import java.security.KeyStore
import java.security.MessageDigest
import javax.crypto.Cipher
import javax.crypto.KeyGenerator
import javax.crypto.SecretKey
import javax.crypto.spec.GCMParameterSpec
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.coroutines.withContext
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.booleanOrNull
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.intOrNull
import kotlinx.serialization.json.jsonObject
import org.json.JSONArray
import org.json.JSONException
import org.json.JSONObject

/** OAuth/server credentials are encrypted by an Android Keystore key and excluded from backup. */
class AccountSessionStore(context: Context) {
    private val file = AtomicFile(File(context.noBackupFilesDir, "account-session.enc"))
    private val mutex = Mutex()
    private val alias = "gorumi-account-session-v1"

    suspend fun load(baseUrl: String): AuthSession? = mutex.withLock {
        withContext(Dispatchers.IO) {
            if (!file.baseFile.exists()) return@withContext null
            try {
                val bytes = file.openRead().use { it.readBytes() }
                require(bytes.size > 29 && bytes[0] == 1.toByte())
                val cipher = Cipher.getInstance("AES/GCM/NoPadding")
                cipher.init(Cipher.DECRYPT_MODE, key(), GCMParameterSpec(128, bytes.copyOfRange(1, 13)))
                val value = JSONObject(String(cipher.doFinal(bytes.copyOfRange(13, bytes.size)), Charsets.UTF_8))
                if (value.getString("baseUrl") != baseUrl) return@withContext null
                val providers = value.getJSONArray("providers")
                AuthSession(value.getString("accessToken"), value.getString("expiresAt"), value.getString("userId"), List(providers.length()) { providers.getString(it) })
            } catch (_: GeneralSecurityException) {
                file.delete()
                null
            } catch (_: IllegalArgumentException) {
                file.delete()
                null
            } catch (_: JSONException) {
                file.delete()
                null
            }
        }
    }

    suspend fun save(baseUrl: String, session: AuthSession) = mutex.withLock {
        withContext(Dispatchers.IO) {
            require(session.accessToken.isNotBlank() && session.userId.isNotBlank())
            val value = JSONObject().put("baseUrl", baseUrl).put("accessToken", session.accessToken)
                .put("expiresAt", session.expiresAt).put("userId", session.userId).put("providers", JSONArray(session.providers))
            val cipher = Cipher.getInstance("AES/GCM/NoPadding")
            cipher.init(Cipher.ENCRYPT_MODE, key())
            val bytes = byteArrayOf(1) + cipher.iv + cipher.doFinal(value.toString().toByteArray(Charsets.UTF_8))
            atomicWrite(file, bytes)
        }
    }

    suspend fun clear() = mutex.withLock { withContext(Dispatchers.IO) { file.delete() } }

    private fun key(): SecretKey {
        val store = KeyStore.getInstance("AndroidKeyStore").apply { load(null) }
        (store.getKey(alias, null) as? SecretKey)?.let { return it }
        return KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES, "AndroidKeyStore").apply {
            init(KeyGenParameterSpec.Builder(alias, KeyProperties.PURPOSE_ENCRYPT or KeyProperties.PURPOSE_DECRYPT)
                .setBlockModes(KeyProperties.BLOCK_MODE_GCM).setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE)
                .setRandomizedEncryptionRequired(true).build())
        }.generateKey()
    }
}

/** Stable across reauthentication/token rotation, isolated by server and account. */
fun accountNamespace(baseUrl: String, userId: String): String = MessageDigest.getInstance("SHA-256")
    .digest("account\n$baseUrl\n$userId".toByteArray(Charsets.UTF_8)).joinToString("") { "%02x".format(it) }

class AccountDraftStore(private val file: File) {
    private val mutex = Mutex()
    private var content: MutableMap<String, JsonElement> = mutableMapOf()
    suspend fun load(): OnboardingUi = mutex.withLock {
        withContext(Dispatchers.IO) {
            val backup = File("${file.path}.bak")
            val source = when {
                file.exists() -> file
                backup.exists() -> backup
                else -> null
            }
            if (source != null) {
                content = Json.parseToJsonElement(source.readText(Charsets.UTF_8)).jsonObject.toMutableMap()
            }
            val answers = content["answers"] as? JsonObject
            OnboardingUi(
                step = (content["step"] as? JsonPrimitive)?.intOrNull ?: 0,
                name = (content["name"] as? JsonPrimitive)?.contentOrNull.orEmpty(),
                temperament = (content["temperament"] as? JsonPrimitive)?.contentOrNull.orEmpty(),
                answers = answers?.mapValues { (_, v) -> (v as? JsonPrimitive)?.contentOrNull.orEmpty() } ?: emptyMap(),
                ageConfirmed = (content["ageConfirmed"] as? JsonPrimitive)?.booleanOrNull ?: false,
                sharedTrainingConsent = (content["sharedTrainingConsent"] as? JsonPrimitive)?.booleanOrNull ?: false,
            )
        }
    }
    suspend fun saveOnboarding(value: OnboardingUi) = mutex.withLock {
        withContext(Dispatchers.IO) {
            content["step"] = JsonPrimitive(value.step)
            content["name"] = JsonPrimitive(value.name)
            content["temperament"] = JsonPrimitive(value.temperament)
            content["answers"] = JsonObject(value.answers.mapValues { (_, v) -> JsonPrimitive(v) })
            content["ageConfirmed"] = JsonPrimitive(value.ageConfirmed)
            content["sharedTrainingConsent"] = JsonPrimitive(value.sharedTrainingConsent)
            atomicWriteFile(file, JsonObject(content).toString().toByteArray(Charsets.UTF_8))
        }
    }
    suspend fun readDraft(kind: String, id: String): String = mutex.withLock {
        ((content[kind] as? JsonObject)?.get(id) as? JsonPrimitive)?.contentOrNull.orEmpty()
    }
    suspend fun saveDraft(kind: String, id: String, value: String) = mutex.withLock {
        withContext(Dispatchers.IO) {
            val values = (content[kind] as? JsonObject)?.toMutableMap() ?: mutableMapOf()
            values[id] = JsonPrimitive(value)
            content[kind] = JsonObject(values)
            atomicWriteFile(file, JsonObject(content).toString().toByteArray(Charsets.UTF_8))
        }
    }
    suspend fun clear() = mutex.withLock {
        withContext(Dispatchers.IO) {
            content.clear()
            file.delete()
            File("${file.path}.bak").delete()
        }
    }
}

private fun atomicWriteFile(target: File, bytes: ByteArray) {
    val parent = target.parentFile
    parent?.mkdirs()
    val temp = File.createTempFile(target.name, ".tmp", parent)
    try {
        FileOutputStream(temp).use { out ->
            out.write(bytes)
            out.fd.sync()
        }
        try {
            Files.move(temp.toPath(), target.toPath(), StandardCopyOption.REPLACE_EXISTING, StandardCopyOption.ATOMIC_MOVE)
        } catch (_: AtomicMoveNotSupportedException) {
            Files.move(temp.toPath(), target.toPath(), StandardCopyOption.REPLACE_EXISTING)
        }
    } finally {
        if (temp.exists()) temp.delete()
    }
}

private fun atomicWrite(file: AtomicFile, bytes: ByteArray) {
    file.baseFile.parentFile?.mkdirs()
    val stream = file.startWrite()
    try { stream.write(bytes); file.finishWrite(stream) }
    catch (failure: Throwable) { file.failWrite(stream); throw failure }
}

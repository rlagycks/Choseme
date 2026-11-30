package com.gorumi.app

import android.content.Context
import android.security.keystore.KeyGenParameterSpec
import android.security.keystore.KeyProperties
import android.util.AtomicFile
import com.gorumi.app.ui.OnboardingUi
import com.gorumi.core.AuthSession
import java.io.File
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
import org.json.JSONArray
import org.json.JSONObject

/** OAuth/server credentials are encrypted by an Android Keystore key and excluded from backup. */
class AccountSessionStore(context: Context) {
    private val file = AtomicFile(File(context.noBackupFilesDir, "account-session.enc"))
    private val mutex = Mutex()
    private val alias = "gorumi-account-session-v1"

    suspend fun load(baseUrl: String): AuthSession? = mutex.withLock {
        withContext(Dispatchers.IO) {
            if (!file.baseFile.exists()) return@withContext null
            val bytes = file.openRead().use { it.readBytes() }
            require(bytes.size > 29 && bytes[0] == 1.toByte())
            val cipher = Cipher.getInstance("AES/GCM/NoPadding")
            cipher.init(Cipher.DECRYPT_MODE, key(), GCMParameterSpec(128, bytes.copyOfRange(1, 13)))
            val value = JSONObject(String(cipher.doFinal(bytes.copyOfRange(13, bytes.size)), Charsets.UTF_8))
            if (value.getString("baseUrl") != baseUrl) return@withContext null
            val providers = value.getJSONArray("providers")
            AuthSession(value.getString("accessToken"), value.getString("expiresAt"), value.getString("userId"), List(providers.length()) { providers.getString(it) })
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

class AccountDraftStore(file: File) {
    private val file = AtomicFile(file)
    private val mutex = Mutex()
    private var content = JSONObject()
    suspend fun load(): OnboardingUi = mutex.withLock {
        withContext(Dispatchers.IO) {
            if (file.baseFile.exists()) content = JSONObject(file.openRead().bufferedReader().use { it.readText() })
            val answers = content.optJSONObject("answers") ?: JSONObject()
            OnboardingUi(
                step = content.optInt("step"),
                name = content.optString("name"),
                temperament = content.optString("temperament"),
                answers = answers.keys().asSequence().associateWith { answers.getString(it) },
                ageConfirmed = content.optBoolean("ageConfirmed", false),
                sharedTrainingConsent = content.optBoolean("sharedTrainingConsent", false),
            )
        }
    }
    suspend fun saveOnboarding(value: OnboardingUi) = mutex.withLock {
        withContext(Dispatchers.IO) {
            content.put("step", value.step).put("name", value.name).put("temperament", value.temperament)
                .put("answers", JSONObject(value.answers))
                .put("ageConfirmed", value.ageConfirmed)
                .put("sharedTrainingConsent", value.sharedTrainingConsent)
            atomicWrite(file, content.toString().toByteArray(Charsets.UTF_8))
        }
    }
    suspend fun readDraft(kind: String, id: String): String = mutex.withLock { content.optJSONObject(kind)?.optString(id).orEmpty() }
    suspend fun saveDraft(kind: String, id: String, value: String) = mutex.withLock {
        withContext(Dispatchers.IO) {
            val values = content.optJSONObject(kind) ?: JSONObject()
            values.put(id, value); content.put(kind, values)
            atomicWrite(file, content.toString().toByteArray(Charsets.UTF_8))
        }
    }
    suspend fun clear() = mutex.withLock { withContext(Dispatchers.IO) { content = JSONObject(); file.delete() } }
}

private fun atomicWrite(file: AtomicFile, bytes: ByteArray) {
    file.baseFile.parentFile?.mkdirs()
    val stream = file.startWrite()
    try { stream.write(bytes); file.finishWrite(stream) }
    catch (failure: Throwable) { file.failWrite(stream); throw failure }
}

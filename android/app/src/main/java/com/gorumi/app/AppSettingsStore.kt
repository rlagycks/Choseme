package com.gorumi.app

import android.content.Context
import java.io.File
import java.io.IOException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive

class AppSettingsStore(private val context: Context) {
    private val preferences = context.getSharedPreferences("connection", Context.MODE_PRIVATE)

    fun load(): ConnectionSettings? {
        // ADB can provision only the debuggable app's private directory. No token is baked into an APK.
        val provisioning = File(context.filesDir, "dev-connection.json")
        if (BuildConfig.DEBUG && provisioning.exists()) {
            val data = Json.parseToJsonElement(provisioning.readText()).jsonObject
            val settings = validateConnection(
                data.getValue("baseUrl").jsonPrimitive.content,
                data.getValue("token").jsonPrimitive.content,
                true,
            )
            write(settings)
            provisioning.delete()
        }
        val url = preferences.getString("url", null) ?: return null
        val token = preferences.getString("token", null) ?: return null
        return validateConnection(url, token, BuildConfig.DEBUG)
    }

    suspend fun save(settings: ConnectionSettings) = withContext(Dispatchers.IO) { write(settings) }

    private fun write(settings: ConnectionSettings) {
        if (!preferences.edit().putString("url", settings.baseUrl).putString("token", settings.token).commit()) {
            throw IOException("Connection settings could not be saved")
        }
    }
}

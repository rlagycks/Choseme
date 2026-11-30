package com.gorumi.app

import java.net.URI

data class ConnectionSettings(val baseUrl: String, val token: String)

fun validateBaseUrl(rawUrl: String, allowCleartext: Boolean): String {
    val url = rawUrl.trim()
    require(url.length <= 2048) { "서버 주소를 확인해 주세요." }
    val uri = try { URI(url) } catch (_: Exception) { throw IllegalArgumentException("서버 주소를 확인해 주세요.") }
    require(uri.scheme == "https" || (allowCleartext && uri.scheme == "http")) { "허용되지 않는 연결 방식이에요." }
    require(!uri.host.isNullOrBlank() && uri.rawUserInfo == null && uri.rawQuery == null && uri.rawFragment == null && (uri.port == -1 || uri.port in 1..65535)) { "서버 주소만 입력해 주세요." }
    return url.trimEnd('/') + "/"
}

fun validateConnection(rawUrl: String, rawToken: String, allowCleartext: Boolean): ConnectionSettings {
    val baseUrl = validateBaseUrl(rawUrl, allowCleartext)
    val token = rawToken.trim()
    require(token.isNotBlank() && token.length <= 4096 && token.all { it.code in 33..126 }) { "유효한 개발 토큰을 입력해 주세요." }
    return ConnectionSettings(baseUrl, token)
}

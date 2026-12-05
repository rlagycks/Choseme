package com.gorumi.app

import android.app.Application
import androidx.activity.ComponentActivity
import androidx.credentials.ClearCredentialStateRequest
import androidx.credentials.CredentialManager
import androidx.credentials.CustomCredential
import androidx.credentials.GetCredentialRequest
import com.google.android.libraries.identity.googleid.GetSignInWithGoogleOption
import com.google.android.libraries.identity.googleid.GoogleIdTokenCredential
import com.kakao.sdk.common.KakaoSdk
import com.kakao.sdk.common.model.ClientError
import com.kakao.sdk.common.model.ClientErrorCause
import com.kakao.sdk.auth.TokenManagerProvider
import com.kakao.sdk.auth.model.OAuthToken
import com.kakao.sdk.auth.model.Prompt
import com.kakao.sdk.user.UserApiClient
import kotlinx.coroutines.suspendCancellableCoroutine
import kotlin.coroutines.resume
import kotlin.coroutines.resumeWithException

class GorumiApplication : Application() {
    override fun onCreate() {
        super.onCreate()
        if (BuildConfig.KAKAO_NATIVE_APP_KEY.isNotBlank()) KakaoSdk.init(this, BuildConfig.KAKAO_NATIVE_APP_KEY)
    }
}

/** Provider tokens are returned transiently for server validation and are never application identities. */
object OAuthBridge {
    suspend fun token(activity: ComponentActivity, provider: String, nonce: String?, reauthenticate: Boolean): String = when (provider) {
        "google" -> {
            require(BuildConfig.GOOGLE_WEB_CLIENT_ID.isNotBlank())
            val option = GetSignInWithGoogleOption.Builder(BuildConfig.GOOGLE_WEB_CLIENT_ID).setNonce(requireNotNull(nonce)).build()
            val response = CredentialManager.create(activity).getCredential(activity, GetCredentialRequest.Builder().addCredentialOption(option).build())
            val credential = response.credential
            require(credential is CustomCredential && credential.type == GoogleIdTokenCredential.TYPE_GOOGLE_ID_TOKEN_CREDENTIAL)
            GoogleIdTokenCredential.createFrom(credential.data).idToken
        }
        "kakao" -> {
            require(BuildConfig.KAKAO_NATIVE_APP_KEY.isNotBlank())
            suspendCancellableCoroutine { continuation ->
                val accountCallback: (OAuthToken?, Throwable?) -> Unit = { value, failure ->
                    if (continuation.isActive) {
                        if (failure != null) continuation.resumeWithException(failure)
                        else if (value != null) continuation.resume(value.accessToken)
                        else continuation.resumeWithException(IllegalStateException("Provider did not return credentials"))
                    }
                }
                if (!reauthenticate && UserApiClient.instance.isKakaoTalkLoginAvailable(activity)) {
                    UserApiClient.instance.loginWithKakaoTalk(activity) { value, failure ->
                        if (!continuation.isActive) return@loginWithKakaoTalk
                        when {
                            value != null -> continuation.resume(value.accessToken)
                            failure is ClientError && failure.reason == ClientErrorCause.Cancelled ->
                                continuation.resumeWithException(failure)
                            else -> UserApiClient.instance.loginWithKakaoAccount(
                                activity,
                                prompts = listOf(Prompt.SELECT_ACCOUNT),
                                callback = accountCallback,
                            )
                        }
                    }
                } else {
                    // Explicit password reauthentication for sensitive account operations; account chooser otherwise.
                    UserApiClient.instance.loginWithKakaoAccount(
                        activity,
                        prompts = listOf(if (reauthenticate) Prompt.LOGIN else Prompt.SELECT_ACCOUNT),
                        callback = accountCallback,
                    )
                }
            }
        }
        else -> error("Unsupported identity provider")
    }

    suspend fun clear(activity: ComponentActivity) {
        runCatching { CredentialManager.create(activity).clearCredentialState(ClearCredentialStateRequest()) }
        if (BuildConfig.KAKAO_NATIVE_APP_KEY.isNotBlank()) TokenManagerProvider.instance.manager.clear()
    }
}

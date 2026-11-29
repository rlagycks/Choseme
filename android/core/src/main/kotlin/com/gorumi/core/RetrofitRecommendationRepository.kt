package com.gorumi.core

import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable
import kotlinx.serialization.json.Json
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.HttpUrl.Companion.toHttpUrl
import retrofit2.Response
import retrofit2.Retrofit
import retrofit2.converter.kotlinx.serialization.asConverterFactory
import retrofit2.http.Body
import retrofit2.http.GET
import retrofit2.http.POST
import retrofit2.http.Path
import java.util.concurrent.TimeUnit

@Serializable
private data class CreateConversationBody(
    @SerialName("request_id") val requestId: String,
    val message: String,
    val candidates: List<String>? = null,
)

private interface RecommendationApi {
    @GET("health/ready") suspend fun ready(): Response<Readiness>
    @POST("v1/conversations") suspend fun create(@Body body: CreateConversationBody): Response<RecommendationJob>
    @POST("v1/conversations/{id}/requests")
    suspend fun followup(@Path("id") id: String, @Body body: RequestPayload): Response<RecommendationJob>
    @GET("v1/requests/{id}") suspend fun request(@Path("id") id: String): Response<RecommendationJob>
    @GET("v1/conversations/{id}") suspend fun conversation(@Path("id") id: String): Response<ConversationResponse>
}

class RetrofitRecommendationRepository private constructor(
    private val api: RecommendationApi,
    private val json: Json,
) : RecommendationRepository {
    override suspend fun ready(): Readiness {
        val response = api.ready()
        if (response.isSuccessful) return response.requireBody()
        if (response.code() == 503) {
            val body = response.errorBody()?.use { it.string() }
            if (body != null) return json.decodeFromString<Readiness>(body)
        }
        response.errorBody()?.close()
        throw ApiException(response.code())
    }

    override suspend fun submit(request: PendingRequest): RecommendationJob {
        val payload = request.payload
        val response = if (request.conversationId == null) {
            api.create(CreateConversationBody(payload.requestId, requireNotNull(payload.message), payload.candidates))
        } else {
            api.followup(request.conversationId, payload)
        }
        return response.requireBody()
    }

    override suspend fun getRequest(requestId: String) = api.request(requestId).requireBody()
    override suspend fun getConversation(conversationId: String) = api.conversation(conversationId).requireBody()

    companion object {
        fun create(baseUrl: String, token: String): RetrofitRecommendationRepository {
            require(token.isNotBlank()) { "A local development token is required" }
            val url = baseUrl.toHttpUrl()
            require(url.username.isEmpty() && url.password.isEmpty()) { "URL credentials are unsupported" }
            require(url.query == null && url.fragment == null) { "Base URL must not contain query or fragment" }
            val normalized = if (url.encodedPath.endsWith("/")) url else url.newBuilder().addPathSegment("").build()
            val json = Json { ignoreUnknownKeys = true; encodeDefaults = true; explicitNulls = false }
            val client = OkHttpClient.Builder()
                .connectTimeout(10, TimeUnit.SECONDS)
                .readTimeout(15, TimeUnit.SECONDS)
                .callTimeout(20, TimeUnit.SECONDS)
                .followRedirects(false)
                .followSslRedirects(false)
                .addInterceptor { chain ->
                    chain.proceed(chain.request().newBuilder().header("Authorization", "Bearer $token").build())
                }
                .build()
            val api = Retrofit.Builder().baseUrl(normalized).client(client)
                .addConverterFactory(json.asConverterFactory("application/json".toMediaType()))
                .build().create(RecommendationApi::class.java)
            return RetrofitRecommendationRepository(api, json)
        }
    }
}

private fun <T> Response<T>.requireBody(): T {
    if (!isSuccessful) {
        errorBody()?.close()
        throw ApiException(code())
    }
    return body() ?: throw ApiException(502)
}

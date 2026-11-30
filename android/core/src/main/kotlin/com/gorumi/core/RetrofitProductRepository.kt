package com.gorumi.core

import kotlinx.serialization.json.Json
import okhttp3.HttpUrl.Companion.toHttpUrl
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import retrofit2.Response
import retrofit2.Retrofit
import retrofit2.converter.kotlinx.serialization.asConverterFactory
import retrofit2.http.*
import java.util.concurrent.TimeUnit

private interface ProductApi {
    @GET("v1/auth/config") suspend fun config(): Response<AuthConfig>
    @POST("v1/auth/challenges") suspend fun challenge(): Response<AuthChallenge>
    @POST("v1/auth/exchange") suspend fun exchange(@Body proof: AuthProof): Response<AuthSession>
    @POST("v1/auth/development") suspend fun development(@Body body: DevelopmentLogin): Response<AuthSession>
    @GET("v1/auth/session") suspend fun session(): Response<AuthSession>
    @POST("v1/auth/logout") suspend fun logout(): Response<Unit>
    @POST("v1/auth/identities") suspend fun link(@Body proof: AuthProof): Response<AuthSession>
    @HTTP(method = "DELETE", path = "v1/auth/identities/{provider}", hasBody = true)
    suspend fun unlink(@Path("provider") provider: String, @Body proof: AuthProof): Response<AuthSession>
    @HTTP(method = "DELETE", path = "v1/auth/account", hasBody = true)
    suspend fun deleteAccount(@Body proof: AuthProof): Response<Unit>
    @GET("v1/profile") suspend fun profile(): Response<ProductProfile>
    @POST("v1/pet") suspend fun createPet(@Body body: CreatePet): Response<ProductProfile>
    @PATCH("v1/pet") suspend fun rename(@Body body: RenamePet): Response<ProductProfile>
    @PUT("v1/consent") suspend fun updateConsent(@Body body: ConsentUpdate): Response<ProductProfile>
    @GET("v1/tastes") suspend fun learnedTastes(): Response<LearnedTastes>
    @POST("v1/tastes/corrections") suspend fun correctTaste(@Body body: TasteCorrectionRequest): Response<LearnedTastes>
    @DELETE("v1/tastes/corrections") suspend fun restoreTaste(@Query("key") key: String): Response<LearnedTastes>
    @PUT("v1/initial-answers/{id}") suspend fun initial(@Path("id") id: String, @Body body: InitialAnswer): Response<ProductProfile>
    @GET("v1/daily-questions") suspend fun daily(@Query("date") date: String?): Response<DailyQuestions>
    @GET("v1/daily-history") suspend fun dailyHistory(): Response<DailyHistory>
    @GET("v1/daily-questions/{id}") suspend fun detail(@Path("id") id: String): Response<DailyDetail>
    @POST("v1/daily-questions/{id}/open") suspend fun open(@Path("id") id: String): Response<DailyDetail>
    @PUT("v1/daily-questions/{id}/reactions") suspend fun react(@Path("id") id: String, @Body body: DailyReaction): Response<DailyDetail>
    @PUT("v1/daily-questions/{id}/learning") suspend fun dailyLearning(@Path("id") id: String, @Body body: LearningState): Response<DailyDetail>
    @DELETE("v1/daily-questions/{id}") suspend fun deleteDaily(@Path("id") id: String): Response<Unit>
    @GET("v1/conversations") suspend fun conversations(): Response<ServerConversations>
    @GET("v1/conversations/{id}/feedback") suspend fun feedback(@Path("id") id: String): Response<ConversationFeedback>
    @PUT("v1/conversations/{id}/ratings/{requestId}") suspend fun rate(@Path("id") id: String, @Path("requestId") requestId: String, @Body body: FeedbackValue): Response<ConversationFeedback>
    @PUT("v1/conversations/{id}/actual-choice") suspend fun actualChoice(@Path("id") id: String, @Body body: FeedbackValue): Response<ConversationFeedback>
    @PUT("v1/conversations/{id}/learning") suspend fun conversationLearning(@Path("id") id: String, @Body body: LearningState): Response<ConversationFeedback>
    @DELETE("v1/conversations/{id}") suspend fun deleteConversation(@Path("id") id: String): Response<Unit>
}

class RetrofitProductRepository private constructor(private val api: ProductApi) : ProductRepository {
    override suspend fun authConfig() = api.config().required()
    override suspend fun challenge() = api.challenge().required()
    override suspend fun exchange(proof: AuthProof) = api.exchange(proof).required()
    override suspend fun developmentLogin(profile: String) = api.development(DevelopmentLogin(profile)).required()
    override suspend fun session() = api.session().required()
    override suspend fun logout() = api.logout().completed()
    override suspend fun link(proof: AuthProof) = api.link(proof).required()
    override suspend fun unlink(provider: String, proof: AuthProof) = api.unlink(provider, proof).required()
    override suspend fun deleteAccount(proof: AuthProof) = api.deleteAccount(proof).completed()
    override suspend fun profile() = api.profile().required()
    override suspend fun createPet(body: CreatePet) = api.createPet(body).required()
    override suspend fun renamePet(name: String) = api.rename(RenamePet(name)).required()
    override suspend fun updateConsent(sharedTrainingConsent: Boolean) = api.updateConsent(ConsentUpdate(sharedTrainingConsent)).required()
    override suspend fun learnedTastes() = api.learnedTastes().required()
    override suspend fun correctTaste(key: String, label: String) = api.correctTaste(TasteCorrectionRequest(key, label)).required()
    override suspend fun restoreTaste(key: String) = api.restoreTaste(key).required()
    override suspend fun initialAnswer(id: String, optionId: String?) = api.initial(id, InitialAnswer(optionId)).required()
    override suspend fun dailyQuestions(date: String?) = api.daily(date).required()
    override suspend fun dailyHistory() = api.dailyHistory().required()
    override suspend fun dailyDetail(id: String) = api.detail(id).required()
    override suspend fun openDaily(id: String) = api.open(id).required()
    override suspend fun reactDaily(id: String, reaction: DailyReaction) = api.react(id, reaction).required()
    override suspend fun dailyLearning(id: String, included: Boolean) = api.dailyLearning(id, LearningState(included)).required()
    override suspend fun deleteDaily(id: String) = api.deleteDaily(id).completed()
    override suspend fun conversations() = api.conversations().required()
    override suspend fun feedback(id: String) = api.feedback(id).required()
    override suspend fun rate(id: String, requestId: String, value: String?) = api.rate(id, requestId, FeedbackValue(value)).required()
    override suspend fun actualChoice(id: String, value: String?) = api.actualChoice(id, FeedbackValue(value)).required()
    override suspend fun conversationLearning(id: String, included: Boolean) = api.conversationLearning(id, LearningState(included)).required()
    override suspend fun deleteConversation(id: String) = api.deleteConversation(id).completed()

    companion object {
        fun create(baseUrl: String, token: String? = null): RetrofitProductRepository {
            val url = baseUrl.toHttpUrl()
            require(url.username.isEmpty() && url.password.isEmpty() && url.query == null && url.fragment == null)
            require(token == null || token.all { it.code in 33..126 })
            val normalized = if (url.encodedPath.endsWith('/')) url else url.newBuilder().addPathSegment("").build()
            // Null is significant: clearing one response must send value:null, never omit it.
            val json = Json { ignoreUnknownKeys = true; encodeDefaults = true; explicitNulls = true }
            val client = OkHttpClient.Builder().connectTimeout(10, TimeUnit.SECONDS)
                .readTimeout(35, TimeUnit.SECONDS).callTimeout(40, TimeUnit.SECONDS)
                .followRedirects(false).followSslRedirects(false)
                .addInterceptor { chain ->
                    val builder = chain.request().newBuilder()
                    if (!token.isNullOrBlank()) builder.header("Authorization", "Bearer $token")
                    chain.proceed(builder.build())
                }.build()
            val api = Retrofit.Builder().baseUrl(normalized).client(client)
                .addConverterFactory(json.asConverterFactory("application/json".toMediaType()))
                .build().create(ProductApi::class.java)
            return RetrofitProductRepository(api)
        }
    }
}
private fun <T> Response<T>.required(): T {
    if (!isSuccessful) { errorBody()?.close(); throw ApiException(code()) }
    return body() ?: throw ApiException(502)
}
private fun Response<Unit>.completed() {
    if (!isSuccessful) { errorBody()?.close(); throw ApiException(code()) }
}

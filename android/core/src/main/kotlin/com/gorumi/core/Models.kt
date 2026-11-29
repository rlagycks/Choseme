package com.gorumi.core

import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable
import kotlinx.serialization.json.JsonObject

@Serializable
enum class JobStatus {
    @SerialName("queued") QUEUED,
    @SerialName("running") RUNNING,
    @SerialName("needs_candidates") NEEDS_CANDIDATES,
    @SerialName("needs_clarification") NEEDS_CLARIFICATION,
    @SerialName("no_candidates") NO_CANDIDATES,
    @SerialName("succeeded") SUCCEEDED,
    @SerialName("failed") FAILED;

    val isPending: Boolean get() = this == QUEUED || this == RUNNING
}

@Serializable
data class Recommendation(
    val id: String,
    val name: String,
    val reason: String? = null,
    val family: String? = null,
    @SerialName("experience_group") val experienceGroup: String? = null,
    val tags: List<String> = emptyList(),
)

@Serializable
data class RecommendationResult(
    val status: JobStatus,
    val reply: String,
    val recommendation: Recommendation? = null,
    val metadata: JsonObject = JsonObject(emptyMap()),
)

@Serializable
data class ServerError(val code: String, val message: String)

@Serializable
data class RecommendationJob(
    @SerialName("request_id") val requestId: String,
    @SerialName("conversation_id") val conversationId: String,
    val status: JobStatus,
    val result: RecommendationResult? = null,
    val error: ServerError? = null,
    @SerialName("created_at") val createdAt: String,
    @SerialName("updated_at") val updatedAt: String,
)

@Serializable
data class ConversationResponse(
    @SerialName("conversation_id") val conversationId: String,
    val state: JsonObject = JsonObject(emptyMap()),
    val requests: List<RecommendationJob> = emptyList(),
)

@Serializable
data class Readiness(val status: String) {
    val isReady: Boolean get() = status == "ready"
}

@Serializable
data class RequestPayload(
    @SerialName("request_id") val requestId: String,
    val message: String? = null,
    val action: String = "message",
    val candidates: List<String>? = null,
    @SerialName("skip_clarification") val skipClarification: Boolean = false,
)

/** The target is immutable: a lost create response must retry the create endpoint. */
@Serializable
data class PendingRequest(
    val conversationId: String?,
    val payload: RequestPayload,
    val title: String,
)

@Serializable
data class ConversationTurn(
    val input: String,
    val job: RecommendationJob,
    val request: PendingRequest? = null,
)

@Serializable
data class ConversationRecord(
    val conversationId: String,
    val title: String,
    val turns: List<ConversationTurn> = emptyList(),
)

@Serializable
data class SessionSnapshot(
    val schemaVersion: Int = 1,
    val currentConversationId: String? = null,
    val draft: String = "",
    val pending: PendingRequest? = null,
    val lastRequest: PendingRequest? = null,
    val conversations: List<ConversationRecord> = emptyList(),
)

interface SessionStore {
    suspend fun load(): SessionSnapshot
    /** Must complete only after an atomic durable write. Failed writes must throw. */
    suspend fun save(snapshot: SessionSnapshot)
}

data class ConversationSummary(
    val conversationId: String,
    val title: String,
    val status: JobStatus?,
)

data class UserFacingError(val message: String, val retryable: Boolean = true, val code: String = "network")

data class ConversationUiState(
    val draft: String = "",
    val conversationId: String? = null,
    val title: String = "",
    val latestJob: RecommendationJob? = null,
    val previousRecommendation: Recommendation? = null,
    val history: List<ConversationTurn> = emptyList(),
    val conversations: List<ConversationSummary> = emptyList(),
    val isBusy: Boolean = false,
    val error: UserFacingError? = null,
    val isRestoring: Boolean = true,
    val hasPendingRequest: Boolean = false,
) {
    val canSubmit: Boolean get() = !isBusy && !isRestoring && !hasPendingRequest
}

interface RecommendationRepository {
    suspend fun ready(): Readiness
    suspend fun submit(request: PendingRequest): RecommendationJob
    suspend fun getRequest(requestId: String): RecommendationJob
    suspend fun getConversation(conversationId: String): ConversationResponse
}

class ApiException(val statusCode: Int) : Exception("HTTP $statusCode")

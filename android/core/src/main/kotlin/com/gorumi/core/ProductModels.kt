package com.gorumi.core

import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable

@Serializable data class AuthConfig(
    @SerialName("google_enabled") val googleEnabled: Boolean = false,
    @SerialName("kakao_enabled") val kakaoEnabled: Boolean = false,
    @SerialName("development_enabled") val developmentEnabled: Boolean = false,
)
@Serializable data class AuthChallenge(@SerialName("challenge_id") val challengeId: String, val nonce: String)
@Serializable data class AuthSession(
    @SerialName("access_token") val accessToken: String = "",
    @SerialName("expires_at") val expiresAt: String,
    @SerialName("user_id") val userId: String,
    val providers: List<String> = emptyList(),
)
@Serializable data class AuthProof(
    val provider: String,
    val token: String,
    @SerialName("challenge_id") val challengeId: String? = null,
    val confirm: Boolean = false,
)
@Serializable data class DevelopmentLogin(val profile: String = "local")
@Serializable data class ChoiceOption(val id: String, val text: String)
@Serializable data class PetProfile(
    val name: String,
    val temperament: String,
    val stage: String,
    val score: Int,
    @SerialName("today_earned") val todayEarned: Int,
    @SerialName("daily_cap") val dailyCap: Int = 10,
    @SerialName("next_stage_at") val nextStageAt: Int? = null,
    @SerialName("age_confirmed") val ageConfirmed: Boolean = true,
    @SerialName("shared_training_consent") val sharedTrainingConsent: Boolean = false,
)
@Serializable data class InitialQuestion(
    val id: String,
    val prompt: String,
    val options: List<ChoiceOption>,
    val answer: String? = null,
    val editable: Boolean = true,
    @SerialName("first_answered_date") val firstAnsweredDate: String? = null,
)
@Serializable data class ProductProfile(
    @SerialName("user_id") val userId: String,
    @SerialName("server_date") val serverDate: String,
    val pet: PetProfile? = null,
    @SerialName("initial_questions") val initialQuestions: List<InitialQuestion> = emptyList(),
)
@Serializable data class CreatePet(
    val name: String,
    val temperament: String,
    val answers: Map<String, String> = emptyMap(),
    @SerialName("age_confirmed") val ageConfirmed: Boolean = true,
    @SerialName("shared_training_consent") val sharedTrainingConsent: Boolean = false,
)
@Serializable data class ConsentUpdate(@SerialName("shared_training_consent") val sharedTrainingConsent: Boolean)
@Serializable data class TasteEvidence(
    @SerialName("source_type") val sourceType: String,
    @SerialName("source_id") val sourceId: String,
    val meaning: String,
    val question: String,
    val detail: String,
)
@Serializable data class LearnedTaste(
    val key: String,
    val label: String,
    val evidence: List<TasteEvidence> = emptyList(),
)
@Serializable data class CorrectedTaste(
    val key: String,
    val label: String,
    @SerialName("corrected_at") val correctedAt: String,
)
@Serializable data class LearnedTastes(
    @SerialName("pet_temperament") val petTemperament: String? = null,
    @SerialName("enough_evidence") val enoughEvidence: Boolean = false,
    val tastes: List<LearnedTaste> = emptyList(),
    val corrected: List<CorrectedTaste> = emptyList(),
)
@Serializable data class TasteCorrectionRequest(val key: String, val label: String)
@Serializable data class RenamePet(val name: String)
@Serializable data class InitialAnswer(@SerialName("option_id") val optionId: String?)
@Serializable data class DailySummary(
    val id: String,
    @SerialName("provided_date") val providedDate: String,
    val prompt: String,
    val completed: Boolean = false,
    val deleted: Boolean = false,
    @SerialName("learning_included") val learningIncluded: Boolean = true,
)
@Serializable data class DailyQuestions(
    @SerialName("server_date") val serverDate: String,
    val date: String,
    val completed: Int,
    val total: Int = 3,
    val questions: List<DailySummary>,
)
@Serializable data class DailyHistory(val questions: List<DailySummary> = emptyList())
@Serializable data class PetAnswer(val text: String, val reason: String, val backend: String)
@Serializable data class DailyDetail(
    val id: String,
    @SerialName("provided_date") val providedDate: String,
    val prompt: String,
    val options: List<ChoiceOption>,
    val completed: Boolean,
    val deleted: Boolean = false,
    @SerialName("learning_included") val learningIncluded: Boolean = true,
    @SerialName("server_date") val serverDate: String,
    @SerialName("pet_answer") val petAnswer: PetAnswer? = null,
    val rating: String? = null,
    val answer: String? = null,
    @SerialName("rating_editable") val ratingEditable: Boolean,
    @SerialName("answer_editable") val answerEditable: Boolean,
    @SerialName("rating_needs_confirmation") val ratingNeedsConfirmation: Boolean = false,
    @SerialName("answer_needs_confirmation") val answerNeedsConfirmation: Boolean = false,
)
@Serializable data class DailyReaction(val kind: String, val value: String?, @SerialName("confirm_late") val confirmLate: Boolean = false)
@Serializable data class LearningState(val included: Boolean)
@Serializable data class FeedbackValue(val value: String?)
@Serializable data class ConversationFeedback(
    val ratings: Map<String, String> = emptyMap(),
    @SerialName("actual_choice") val actualChoice: String? = null,
    @SerialName("learning_included") val learningIncluded: Boolean = true,
)
@Serializable data class ServerConversation(val id: String, val title: String, val status: String)
@Serializable data class ServerConversations(val conversations: List<ServerConversation> = emptyList())

interface ProductRepository {
    suspend fun authConfig(): AuthConfig
    suspend fun challenge(): AuthChallenge
    suspend fun exchange(proof: AuthProof): AuthSession
    suspend fun developmentLogin(profile: String = "local"): AuthSession
    suspend fun session(): AuthSession
    suspend fun logout()
    suspend fun link(proof: AuthProof): AuthSession
    suspend fun unlink(provider: String, proof: AuthProof): AuthSession
    suspend fun deleteAccount(proof: AuthProof)
    suspend fun profile(): ProductProfile
    suspend fun createPet(body: CreatePet): ProductProfile
    suspend fun renamePet(name: String): ProductProfile
    suspend fun updateConsent(sharedTrainingConsent: Boolean): ProductProfile
    suspend fun learnedTastes(): LearnedTastes
    suspend fun correctTaste(key: String, label: String): LearnedTastes
    suspend fun restoreTaste(key: String): LearnedTastes
    suspend fun initialAnswer(id: String, optionId: String?): ProductProfile
    suspend fun dailyQuestions(date: String? = null): DailyQuestions
    suspend fun dailyHistory(): DailyHistory
    suspend fun dailyDetail(id: String): DailyDetail
    suspend fun openDaily(id: String): DailyDetail
    suspend fun reactDaily(id: String, reaction: DailyReaction): DailyDetail
    suspend fun dailyLearning(id: String, included: Boolean): DailyDetail
    suspend fun deleteDaily(id: String)
    suspend fun conversations(): ServerConversations
    suspend fun feedback(id: String): ConversationFeedback
    suspend fun rate(id: String, requestId: String, value: String?): ConversationFeedback
    suspend fun actualChoice(id: String, value: String?): ConversationFeedback
    suspend fun conversationLearning(id: String, included: Boolean): ConversationFeedback
    suspend fun deleteConversation(id: String)
}

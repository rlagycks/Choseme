package com.gorumi.app.ui

import com.gorumi.app.BuildConfig

/** UI-only values: no credentials, server DTOs, or locally calculated rewards. */
enum class ProductRoute { STARTING, LOGIN, ONBOARDING, MAIN, DAILY_LIST, DAILY_DETAIL, DAILY_HISTORY, INITIAL_QUESTIONS, TASTES, ACCOUNT }

data class ProductUiState(
    val route: ProductRoute = ProductRoute.STARTING,
    val loading: Boolean = false,
    val error: String? = null,
    val notice: String? = null,
    val userId: String? = null,
    val providers: List<String> = emptyList(),
    val googleEnabled: Boolean = false,
    val kakaoEnabled: Boolean = false,
    val developmentEnabled: Boolean = false,
    val allowServerSettings: Boolean = BuildConfig.DEBUG,
    val pet: PetUi? = null,
    val serverDate: String = "",
    val initialQuestions: List<InitialQuestionUi> = emptyList(),
    val todayCompleted: Int? = null,
    val todayTotal: Int = 3,
    val dailyDate: String = "",
    val dailyQuestions: List<DailySummaryUi> = emptyList(),
    val dailyDetail: DailyDetailUi? = null,
    val dailyHistory: List<DailySummaryUi> = emptyList(),
    val onboarding: OnboardingUi = OnboardingUi(),
    val dailyAnswerDraft: String = "",
    val actualChoiceDraft: String = "",
    val currentConversationId: String? = null,
    val currentRequestId: String? = null,
    val feedbackLoaded: Boolean = false,
    val ratings: Map<String, String> = emptyMap(),
    val actualChoice: String? = null,
    val conversationLearningIncluded: Boolean = true,
    val tastesLoaded: Boolean = false,
    val learnedTastes: List<LearnedTasteUi> = emptyList(),
    val correctedTastes: List<CorrectedTasteUi> = emptyList(),
)

data class PetUi(
    val name: String,
    val temperament: String,
    val stage: String,
    val score: Int,
    val todayEarned: Int,
    val dailyCap: Int = 10,
    val nextStageAt: Int? = null,
    val sharedTrainingConsent: Boolean = false,
)

data class ChoiceUi(val id: String, val text: String)

data class InitialQuestionUi(
    val id: String,
    val prompt: String,
    val options: List<ChoiceUi>,
    val answer: String? = null,
    val editable: Boolean = true,
    val firstAnsweredDate: String? = null,
)

data class OnboardingUi(
    val step: Int = 0,
    val name: String = "",
    val temperament: String = "",
    val answers: Map<String, String> = emptyMap(),
    val ageConfirmed: Boolean = false,
    val sharedTrainingConsent: Boolean = false,
)

data class TasteEvidenceUi(
    val sourceType: String,
    val sourceId: String,
    val meaning: String,
    val question: String,
    val detail: String,
)

data class LearnedTasteUi(
    val key: String,
    val label: String,
    val evidence: List<TasteEvidenceUi> = emptyList(),
)

data class CorrectedTasteUi(
    val key: String,
    val label: String,
    val correctedAt: String,
)

data class DailySummaryUi(
    val id: String,
    val providedDate: String,
    val prompt: String,
    val completed: Boolean = false,
    val deleted: Boolean = false,
    val learningIncluded: Boolean = true,
)

data class DailyDetailUi(
    val id: String,
    val providedDate: String,
    val prompt: String,
    val options: List<ChoiceUi> = emptyList(),
    val completed: Boolean = false,
    val deleted: Boolean = false,
    val learningIncluded: Boolean = true,
    val petAnswer: String? = null,
    val petReason: String = "",
    val rating: String? = null,
    val answer: String? = null,
    val ratingEditable: Boolean = false,
    val answerEditable: Boolean = false,
    val ratingNeedsConfirmation: Boolean = false,
    val answerNeedsConfirmation: Boolean = false,
)

sealed interface ProductEvent {
    data class OAuth(val provider: String, val action: String = "login", val targetProvider: String? = null) : ProductEvent
    data class DevLogin(val profile: String = "local") : ProductEvent
    data object Logout : ProductEvent
    data object Refresh : ProductEvent
    data object Back : ProductEvent
    data object OpenDailyList : ProductEvent
    data class OpenDaily(val id: String) : ProductEvent
    data object OpenDailyHistory : ProductEvent
    data object OpenInitial : ProductEvent
    data object OpenTastes : ProductEvent
    data object OpenAccount : ProductEvent
    data class OnboardingDraftChanged(val value: OnboardingUi) : ProductEvent
    data class CreatePet(
        val name: String,
        val temperament: String,
        val answers: Map<String, String>,
        val ageConfirmed: Boolean = true,
        val sharedTrainingConsent: Boolean = false,
    ) : ProductEvent
    data class RenamePet(val name: String) : ProductEvent
    data class InitialAnswer(val id: String, val optionId: String?) : ProductEvent
    data class CorrectTaste(val key: String, val label: String) : ProductEvent
    data class RestoreTaste(val key: String) : ProductEvent
    data class UpdateConsent(val sharedTrainingConsent: Boolean) : ProductEvent
    data class DailyDraftChanged(val text: String) : ProductEvent
    data class SaveDailyReaction(val kind: String, val value: String?, val confirmLate: Boolean = false) : ProductEvent
    data class ToggleDailyLearning(val included: Boolean) : ProductEvent
    data object DeleteDaily : ProductEvent
    data class RateRecommendation(val jobId: String, val value: String?) : ProductEvent
    data class ActualChoiceDraftChanged(val text: String) : ProductEvent
    data class ActualChoice(val value: String?) : ProductEvent
    data class ToggleConversationLearning(val included: Boolean) : ProductEvent
    data object DeleteConversation : ProductEvent
}

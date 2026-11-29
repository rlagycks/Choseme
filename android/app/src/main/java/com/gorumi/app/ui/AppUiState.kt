package com.gorumi.app.ui

enum class AppTab { HOME, ASK, PET }

/** Screen models deliberately contain no server DTOs, credentials, or model internals. */
data class AppUiState(
    val tab: AppTab = AppTab.HOME,
    val draft: String = "",
    val conversationTitle: String = "",
    val status: String = "empty",
    val reply: String = "",
    val recommendation: RecommendationUi? = null,
    val previousRecommendation: RecommendationUi? = null,
    val history: List<HistoryItemUi> = emptyList(),
    val conversations: List<ConversationSummaryUi> = emptyList(),
    val isBusy: Boolean = false,
    val errorMessage: String? = null,
    val canRetry: Boolean = false,
    val canSkip: Boolean = false,
    val canSubmit: Boolean = true,
)

data class RecommendationUi(val id: String, val name: String, val reason: String)

data class HistoryItemUi(
    val id: String,
    val prompt: String = "",
    val reply: String = "",
    val status: String = "",
    val recommendationName: String? = null,
)

data class ConversationSummaryUi(
    val id: String,
    val title: String,
    val status: String,
    val updatedLabel: String = "",
)

sealed interface AppEvent {
    data class SelectTab(val tab: AppTab) : AppEvent
    data class DraftChanged(val text: String) : AppEvent
    data class OpenConversation(val id: String) : AppEvent
    data object Submit : AppEvent
    data object Another : AppEvent
    data object Skip : AppEvent
    data object Retry : AppEvent
    data object NewQuestion : AppEvent
    data object OpenSettings : AppEvent
}

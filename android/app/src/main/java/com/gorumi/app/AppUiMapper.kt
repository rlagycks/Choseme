package com.gorumi.app

import com.gorumi.app.ui.*
import com.gorumi.core.*
import java.util.Locale

fun ConversationUiState.toAppUiState(tab: AppTab): AppUiState {
    val job = latestJob
    val status = when {
        isRestoring -> "recovering"
        isBusy && job?.status?.isPending != true -> "submitting"
        else -> job?.status?.name?.lowercase(Locale.ROOT) ?: "empty"
    }
    val errorMessage = error?.message ?: job?.error?.message
    val currentVisible = !isBusy && !isRestoring && errorMessage == null && job?.status?.isPending != true
    val preserved = if (!currentVisible) {
        job?.takeIf { it.status == JobStatus.SUCCEEDED }?.result?.recommendation ?: previousRecommendation
    } else if (status != "succeeded") previousRecommendation else null
    val earlier = if (currentVisible) history.filterNot { it.job.requestId == job?.requestId } else history
    return AppUiState(
        tab = tab,
        draft = draft,
        conversationTitle = title,
        status = status,
        reply = job?.result?.reply.orEmpty(),
        recommendation = job?.result?.recommendation?.toUi(),
        previousRecommendation = preserved?.toUi(),
        history = earlier.map { turn ->
            HistoryItemUi(turn.job.requestId, turn.input, turn.job.result?.reply.orEmpty(), turn.job.status.name.lowercase(Locale.ROOT), turn.job.result?.recommendation?.name)
        },
        conversations = conversations.map { ConversationSummaryUi(it.conversationId, it.title, it.status?.name?.lowercase(Locale.ROOT) ?: "queued") },
        isBusy = isBusy || isRestoring,
        errorMessage = errorMessage,
        canRetry = error?.retryable == true || job?.status == JobStatus.FAILED || (hasPendingRequest && !isBusy),
        canSkip = !isBusy && job?.status in setOf(JobStatus.NEEDS_CANDIDATES, JobStatus.NEEDS_CLARIFICATION),
        canSubmit = canSubmit,
    )
}

private fun Recommendation.toUi() = RecommendationUi(id, name, reason.orEmpty())

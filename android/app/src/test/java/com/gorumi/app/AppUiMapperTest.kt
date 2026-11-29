package com.gorumi.app

import com.gorumi.app.ui.AppTab
import com.gorumi.core.*
import org.junit.Assert.*
import org.junit.Test

class AppUiMapperTest {
    private val successful = RecommendationJob(
        "request-1", "conversation-1", JobStatus.SUCCEEDED,
        RecommendationResult(JobStatus.SUCCEEDED, "우동은 어때요?", Recommendation("udon", "우동", "따뜻해요")),
        createdAt = "2026-11-28T00:00:00Z", updatedAt = "2026-11-28T00:00:00Z",
    )
    private fun source() = ConversationUiState(
        latestJob = successful, history = listOf(ConversationTurn("음식 추천", successful)), isRestoring = false,
    )

    @Test fun failedRefreshPreservesLastSuccessAsPreviousRecommendationAndHistory() {
        val ui = source().copy(error = UserFacingError("연결 오류")).toAppUiState(AppTab.ASK)
        assertEquals("우동", ui.previousRecommendation?.name)
        assertEquals("request-1", ui.history.single().id)
        assertTrue(ui.canRetry)
    }

    @Test fun refreshInProgressPreservesVisibleSuccessUntilNewResultArrives() {
        val ui = source().copy(isBusy = true).toAppUiState(AppTab.ASK)
        assertEquals("submitting", ui.status)
        assertEquals("우동", ui.previousRecommendation?.name)
        assertEquals(1, ui.history.size)
    }

    @Test fun successfulLatestCardIsNotDuplicatedInEarlierHistory() {
        val ui = source().toAppUiState(AppTab.ASK)
        assertEquals("우동", ui.recommendation?.name)
        assertNull(ui.previousRecommendation)
        assertTrue(ui.history.isEmpty())
    }
}

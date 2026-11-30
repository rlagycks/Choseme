package com.gorumi.app.ui

import androidx.compose.runtime.mutableStateOf
import androidx.compose.ui.test.assertIsDisplayed
import androidx.compose.ui.test.assertIsEnabled
import androidx.compose.ui.test.assertIsNotEnabled
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onNodeWithTag
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performClick
import androidx.compose.ui.test.performScrollTo
import androidx.compose.ui.test.performTextInput
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test

class GorumiAppTest {
    @get:Rule val compose = createComposeRule()

    @Test fun homeOpensAskWithoutInventingPetProgress() {
        val events = mutableListOf<AppEvent>()
        compose.setContent { GorumiApp(AppUiState(), events::add) }
        compose.onNodeWithTag("home_ask").performScrollTo().performClick()
        assertEquals(AppEvent.SelectTab(AppTab.ASK), events.last())
        compose.onNodeWithText("42점", substring = true).assertDoesNotExist()
    }

    @Test fun emptyOrBusyInputCannotBeSubmitted() {
        val state = mutableStateOf(AppUiState(tab = AppTab.ASK))
        val events = mutableListOf<AppEvent>()
        compose.setContent { GorumiApp(state.value, events::add) }
        compose.onNodeWithTag("ask_submit").assertIsNotEnabled()
        compose.runOnIdle { state.value = state.value.copy(draft = "저녁 추천", isBusy = true, status = "running") }
        compose.onNodeWithTag("ask_submit").assertIsNotEnabled()
        compose.onNodeWithTag("ask_another").assertDoesNotExist()
        assertTrue(events.isEmpty())
    }

    @Test fun candidateRequestUsesTheExistingFreeTextInput() {
        val state = mutableStateOf(
            AppUiState(tab = AppTab.ASK, status = "needs_candidates", reply = "후보를 알려주세요"),
        )
        val events = mutableListOf<AppEvent>()
        compose.setContent {
            GorumiApp(
                state.value,
                onEvent = { event ->
                    events += event
                    if (event is AppEvent.DraftChanged) state.value = state.value.copy(draft = event.text)
                },
            )
        }
        compose.onNodeWithText("후보를 알려주세요").assertIsDisplayed()
        compose.onNodeWithTag("ask_input").performTextInput("책, 머그컵, 꽃")
        compose.onNodeWithTag("ask_submit").assertIsEnabled().performClick()
        assertEquals("책, 머그컵, 꽃", state.value.draft)
        assertEquals(AppEvent.Submit, events.last())
    }

    @Test fun successfulRecommendationOffersAnotherAndKeepsHistoryCollapsed() {
        val events = mutableListOf<AppEvent>()
        val state = AppUiState(
            tab = AppTab.ASK,
            status = "succeeded",
            recommendation = RecommendationUi("udon", "우동", "따뜻한 후보에서 골랐어요."),
            history = listOf(HistoryItemUi("old", "점심 골라줘", "김밥은 어때요?", "succeeded", "김밥")),
        )
        compose.setContent { GorumiApp(state, events::add) }
        compose.onNodeWithTag("latest_recommendation").assertIsDisplayed()
        compose.onNodeWithTag("ask_another").performScrollTo().performClick()
        assertEquals(AppEvent.Another, events.last())
        compose.onNodeWithText("김밥은 어때요?").assertDoesNotExist()
        compose.onNodeWithTag("ask_history_toggle").performScrollTo().performClick()
        compose.onNodeWithText("김밥은 어때요?").performScrollTo().assertIsDisplayed()
    }

    @Test fun failedRerollLabelsPriorSuccessAndOffersRetry() {
        val events = mutableListOf<AppEvent>()
        compose.setContent {
            GorumiApp(
                AppUiState(
                    tab = AppTab.ASK,
                    status = "failed",
                    errorMessage = "연결을 확인하고 다시 시도해 주세요.",
                    previousRecommendation = RecommendationUi("udon", "우동", "앞선 조건에서 고른 추천이에요."),
                    canRetry = true,
                ),
                events::add,
            )
        }
        compose.onNodeWithTag("latest_recommendation").assertDoesNotExist()
        compose.onNodeWithTag("previous_recommendation").performScrollTo().assertIsDisplayed()
        compose.onNodeWithText("이전 추천").assertIsDisplayed()
        compose.onNodeWithTag("retry").performScrollTo().performClick()
        assertEquals(AppEvent.Retry, events.last())
    }

    @Test fun clarificationCanBeSkippedWithoutSendingADraft() {
        val events = mutableListOf<AppEvent>()
        compose.setContent {
            GorumiApp(
                AppUiState(tab = AppTab.ASK, status = "needs_clarification", reply = "집에서 할까요?", canSkip = true),
                events::add,
            )
        }
        compose.onNodeWithTag("skip_clarification").performScrollTo().performClick()
        assertEquals(AppEvent.Skip, events.last())
    }

    @Test fun uncertainSubmissionOnlyOffersRetryUntilTheSavedRequestIsResolved() {
        compose.setContent {
            GorumiApp(
                AppUiState(
                    tab = AppTab.ASK,
                    draft = "저녁 추천",
                    errorMessage = "접수 여부를 다시 확인해 주세요.",
                    canRetry = true,
                    canSubmit = false,
                ),
                {},
            )
        }
        compose.onNodeWithTag("ask_submit").assertIsNotEnabled()
        compose.onNodeWithTag("new_question").assertIsNotEnabled()
        compose.onNodeWithTag("retry").assertIsEnabled()
    }

    @Test fun overlongDraftIsPreservedAndCannotBeSent() {
        compose.setContent { GorumiApp(AppUiState(tab = AppTab.ASK, draft = "가".repeat(2001)), {}) }
        compose.onNodeWithTag("ask_submit").assertIsNotEnabled()
        compose.onNodeWithText("2001 / 2,000자").assertIsDisplayed()
    }

    @Test fun petHistoryResumesTheSelectedConversation() {
        val events = mutableListOf<AppEvent>()
        compose.setContent {
            GorumiApp(
                AppUiState(
                    tab = AppTab.PET,
                    conversations = listOf(ConversationSummaryUi("conversation-1", "저녁 메뉴 추천", "succeeded")),
                ),
                events::add,
            )
        }
        compose.onNodeWithTag("conversation_conversation-1").performScrollTo().performClick()
        assertEquals(AppEvent.OpenConversation("conversation-1"), events.last())
    }
}

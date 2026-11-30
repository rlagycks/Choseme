package com.gorumi.app.ui

import androidx.compose.runtime.mutableStateOf
import androidx.compose.ui.test.assertIsDisplayed
import androidx.compose.ui.test.assertIsEnabled
import androidx.compose.ui.test.assertIsNotEnabled
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onNodeWithTag
import androidx.compose.ui.test.performClick
import androidx.compose.ui.test.performScrollTo
import org.junit.Assert.assertEquals
import org.junit.Rule
import org.junit.Test

class ProductScreensTest {
    @get:Rule val compose = createComposeRule()

    @Test fun loginShowsEnabledProvidersAndDevelopmentLoginAndEmitsEvents() {
        val appEvents = mutableListOf<AppEvent>()
        val productEvents = mutableListOf<ProductEvent>()
        val productState = ProductUiState(
            route = ProductRoute.LOGIN,
            googleEnabled = true,
            kakaoEnabled = false,
            developmentEnabled = true,
        )

        compose.setContent { GorumiApp(AppUiState(), appEvents::add, productState, productEvents::add) }

        compose.onNodeWithTag("login_google").performScrollTo().assertIsEnabled()
        compose.onNodeWithTag("login_kakao").performScrollTo().assertIsNotEnabled()
        compose.onNodeWithTag("login_development").performScrollTo().assertIsDisplayed()

        compose.onNodeWithTag("login_google").performScrollTo().performClick()
        assertEquals(ProductEvent.OAuth("google"), productEvents.last())

        compose.onNodeWithTag("login_development").performScrollTo().performClick()
        assertEquals(ProductEvent.DevLogin(), productEvents.last())
    }

    @Test fun onboardingStepZeroRequiresTemperamentBeforeNext() {
        val productEvents = mutableListOf<ProductEvent>()
        val productState = ProductUiState(
            route = ProductRoute.ONBOARDING,
            onboarding = OnboardingUi(step = 0),
        )

        compose.setContent { GorumiApp(AppUiState(), {}, productState, productEvents::add) }

        compose.onNodeWithTag("onboarding_next").performScrollTo().assertIsNotEnabled()
        compose.onNodeWithTag("temperament_calm").performScrollTo().performClick()

        assertEquals(
            ProductEvent.OnboardingDraftChanged(OnboardingUi(step = 0, temperament = "calm")),
            productEvents.last(),
        )
    }

    @Test fun onboardingStepTwoValidatesNameLengthAndEmitsCreatePet() {
        val productEvents = mutableListOf<ProductEvent>()
        val productState = mutableStateOf(
            ProductUiState(
                route = ProductRoute.ONBOARDING,
                onboarding = OnboardingUi(step = 2, name = "고르미", temperament = "calm"),
            ),
        )

        compose.setContent { GorumiApp(AppUiState(), {}, productState.value, productEvents::add) }

        compose.onNodeWithTag("create_pet").performScrollTo().assertIsEnabled().performClick()
        assertEquals(ProductEvent.CreatePet("고르미", "calm", emptyMap()), productEvents.last())

        compose.runOnIdle {
            productState.value = productState.value.copy(
                onboarding = productState.value.onboarding.copy(name = "가".repeat(21)),
            )
        }
        compose.onNodeWithTag("create_pet").performScrollTo().assertIsNotEnabled()
    }

    @Test fun mainPetTabDisplaysPetProgressAndOpensRenameDialog() {
        val productEvents = mutableListOf<ProductEvent>()
        val productState = ProductUiState(
            route = ProductRoute.MAIN,
            pet = PetUi(
                name = "고르미",
                temperament = "calm",
                stage = "child",
                score = 45,
                todayEarned = 6,
                dailyCap = 10,
                nextStageAt = 100,
            ),
        )

        compose.setContent { GorumiApp(AppUiState(tab = AppTab.PET), {}, productState, productEvents::add) }

        compose.onNodeWithTag("pet_name").performScrollTo().assertIsDisplayed()
        compose.onNodeWithTag("pet_growth").performScrollTo().assertIsDisplayed()
        compose.onNodeWithTag("growth_daily_cap").performScrollTo().assertIsDisplayed()

        compose.onNodeWithTag("rename_pet").performScrollTo().performClick()
        compose.onNodeWithTag("rename_pet_input").assertIsDisplayed()
        compose.onNodeWithTag("rename_pet_save").assertIsDisplayed()
    }

    @Test fun dailyDetailDirectRatingEmitsSaveWithoutConfirmation() {
        val productEvents = mutableListOf<ProductEvent>()
        val productState = ProductUiState(
            route = ProductRoute.DAILY_DETAIL,
            dailyDetail = DailyDetailUi(
                id = "daily-1",
                providedDate = "2026-11-30",
                prompt = "오늘 점심은?",
                petAnswer = "우동",
                petReason = "따뜻해서 좋아요.",
                ratingEditable = true,
                ratingNeedsConfirmation = false,
            ),
        )

        compose.setContent { GorumiApp(AppUiState(), {}, productState, productEvents::add) }

        compose.onNodeWithTag("daily_pet_answer").performScrollTo().assertIsDisplayed()
        compose.onNodeWithTag("daily_rating_like").performScrollTo().performClick()
        assertEquals(ProductEvent.SaveDailyReaction("rating", "like", false), productEvents.last())
    }

    @Test fun dailyDetailLateRatingRequiresConfirmationDialogBeforeSaving() {
        val productEvents = mutableListOf<ProductEvent>()
        val productState = ProductUiState(
            route = ProductRoute.DAILY_DETAIL,
            dailyDetail = DailyDetailUi(
                id = "daily-2",
                providedDate = "2026-11-29",
                prompt = "어제 저녁은?",
                petAnswer = "비빔밥",
                petReason = "든든해요.",
                ratingEditable = true,
                ratingNeedsConfirmation = true,
            ),
        )

        compose.setContent { GorumiApp(AppUiState(), {}, productState, productEvents::add) }

        compose.onNodeWithTag("daily_pet_answer").performScrollTo().assertIsDisplayed()
        compose.onNodeWithTag("daily_rating_like").performScrollTo().performClick()
        compose.onNodeWithTag("late_reaction_confirm").assertIsDisplayed().performClick()
        assertEquals(ProductEvent.SaveDailyReaction("rating", "like", true), productEvents.last())
    }

    @Test fun accountPreventsUnlinkingLastProviderAndConfirmsLogout() {
        val productEvents = mutableListOf<ProductEvent>()
        val productState = ProductUiState(
            route = ProductRoute.ACCOUNT,
            providers = listOf("google"),
            googleEnabled = true,
            kakaoEnabled = true,
        )

        compose.setContent { GorumiApp(AppUiState(), {}, productState, productEvents::add) }

        compose.onNodeWithTag("unlink_google").performScrollTo().assertIsNotEnabled()
        compose.onNodeWithTag("link_kakao").performScrollTo().assertIsEnabled()

        compose.onNodeWithTag("logout").performScrollTo().performClick()
        compose.onNodeWithTag("logout_confirm").assertIsDisplayed().performClick()
        assertEquals(ProductEvent.Logout, productEvents.last())
    }
}

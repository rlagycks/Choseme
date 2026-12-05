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

    @Test fun onboardingStepTwoValidatesNameLengthAndAgeConfirmAndEmitsCreatePet() {
        val productEvents = mutableListOf<ProductEvent>()
        val productState = mutableStateOf(
            ProductUiState(
                route = ProductRoute.ONBOARDING,
                onboarding = OnboardingUi(step = 2, name = "고르미", temperament = "calm"),
            ),
        )

        compose.setContent {
            GorumiApp(
                AppUiState(),
                {},
                productState.value,
                onProductEvent = { event ->
                    productEvents += event
                    if (event is ProductEvent.OnboardingDraftChanged) {
                        productState.value = productState.value.copy(onboarding = event.value)
                    }
                },
            )
        }

        compose.onNodeWithTag("create_pet").performScrollTo().assertIsNotEnabled()
        compose.onNodeWithTag("onboarding_age_confirm").performScrollTo().performClick()
        compose.onNodeWithTag("onboarding_training_consent").performScrollTo().performClick()
        compose.onNodeWithTag("create_pet").performScrollTo().assertIsEnabled().performClick()
        assertEquals(
            ProductEvent.CreatePet("고르미", "calm", emptyMap(), ageConfirmed = true, sharedTrainingConsent = true),
            productEvents.last(),
        )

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

    @Test fun mainPetTabOpensTastesEvenAtBabyZeroScore() {
        val productEvents = mutableListOf<ProductEvent>()
        val productState = ProductUiState(
            route = ProductRoute.MAIN,
            pet = PetUi("고르미", "calm", "baby", score = 0, todayEarned = 0),
        )

        compose.setContent { GorumiApp(AppUiState(tab = AppTab.PET), {}, productState, productEvents::add) }

        compose.onNodeWithTag("open_tastes").performScrollTo().assertIsEnabled().performClick()
        assertEquals(ProductEvent.OpenTastes, productEvents.last())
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

    @Test fun tastesLoadingHidesEmptyPlaceholderUntilLoaded() {
        val productState = ProductUiState(
            route = ProductRoute.TASTES,
            pet = PetUi("고르미", "calm", "baby", 0, 0),
            loading = true,
            tastesLoaded = false,
            learnedTastes = emptyList(),
        )

        compose.setContent { GorumiApp(AppUiState(), {}, productState, {}) }

        compose.onNodeWithTag("tastes_loading").performScrollTo().assertIsDisplayed()
        compose.onNodeWithTag("tastes_learning_empty").assertDoesNotExist()
    }

    @Test fun tastesEmptyShowsLearningPlaceholder() {
        val productState = ProductUiState(
            route = ProductRoute.TASTES,
            pet = PetUi("고르미", "calm", "baby", 0, 0),
            tastesLoaded = true,
            learnedTastes = emptyList(),
        )

        compose.setContent { GorumiApp(AppUiState(), {}, productState, {}) }

        compose.onNodeWithText("차분한 성격").performScrollTo().assertIsDisplayed()
        compose.onNodeWithTag("tastes_learning_empty").performScrollTo().assertIsDisplayed()
    }

    @Test fun tastesPopulatedSupportsCorrectionConfirmAndRestore() {
        val productEvents = mutableListOf<ProductEvent>()
        val productState = ProductUiState(
            route = ProductRoute.TASTES,
            pet = PetUi("고르미", "curious", "child", 40, 2),
            tastesLoaded = true,
            learnedTastes = listOf(
                LearnedTasteUi(
                    key = "spicy",
                    label = "매운 음식을 피함",
                    evidence = listOf(TasteEvidenceUi("daily", "d1", "순한 메뉴 선택", "오늘 저녁은?", "우동")),
                ),
            ),
            correctedTastes = listOf(
                CorrectedTasteUi(key = "sweet", label = "단 음식 선호", correctedAt = "2026-11-30"),
            ),
        )

        compose.setContent { GorumiApp(AppUiState(), {}, productState, productEvents::add) }

        compose.onNodeWithText("매운 음식을 피함").performScrollTo().assertIsDisplayed()
        compose.onNodeWithText("순한 메뉴 선택").performScrollTo().assertIsDisplayed()
        compose.onNodeWithText("오늘 저녁은?").performScrollTo().assertIsDisplayed()
        compose.onNodeWithText("우동").performScrollTo().assertIsDisplayed()

        compose.onNodeWithTag("correct_taste_spicy").performScrollTo().performClick()
        compose.onNodeWithTag("taste_correct_confirm").assertIsDisplayed().performClick()
        assertEquals(ProductEvent.CorrectTaste("spicy", "매운 음식을 피함"), productEvents.last())

        compose.onNodeWithTag("restore_taste_sweet").performScrollTo().performClick()
        assertEquals(ProductEvent.RestoreTaste("sweet"), productEvents.last())
    }

    @Test fun accountShowsTrainingConsentToggleWhenPetExists() {
        val productEvents = mutableListOf<ProductEvent>()
        val productState = ProductUiState(
            route = ProductRoute.ACCOUNT,
            providers = listOf("google"),
            googleEnabled = true,
            pet = PetUi("고르미", "calm", "baby", 0, 0, sharedTrainingConsent = false),
        )

        compose.setContent { GorumiApp(AppUiState(), {}, productState, productEvents::add) }

        compose.onNodeWithTag("account_training_consent").performScrollTo().performClick()
        assertEquals(ProductEvent.UpdateConsent(true), productEvents.last())
    }

    @Test fun dailyListRendersProgressHandlesEnabledAndDisabledItems() {
        val productEvents = mutableListOf<ProductEvent>()
        val productState = ProductUiState(
            route = ProductRoute.DAILY_LIST,
            dailyDate = "2026-11-30",
            todayCompleted = 1,
            todayTotal = 3,
            dailyQuestions = listOf(
                DailySummaryUi(
                    id = "q1",
                    providedDate = "2026-11-30",
                    prompt = "오늘 점심은?",
                    completed = false,
                    deleted = false,
                ),
                DailySummaryUi(
                    id = "q2",
                    providedDate = "2026-11-30",
                    prompt = "오늘 간식은?",
                    completed = false,
                    deleted = true,
                ),
            ),
        )

        compose.setContent { GorumiApp(AppUiState(), {}, productState, productEvents::add) }

        compose.onNodeWithTag("daily_progress").assertIsDisplayed()
        compose.onNodeWithTag("daily_q2").assertIsNotEnabled()
        compose.onNodeWithTag("daily_q1").assertIsEnabled().performClick()
        assertEquals(ProductEvent.OpenDaily("q1"), productEvents.last())
    }

    @Test fun dailyHistoryRendersProvidedDateAndCardAndEmitsOpenDaily() {
        val productEvents = mutableListOf<ProductEvent>()
        val productState = ProductUiState(
            route = ProductRoute.DAILY_HISTORY,
            dailyHistory = listOf(
                DailySummaryUi(
                    id = "q1",
                    providedDate = "2026-11-29",
                    prompt = "어제 저녁은?",
                    completed = true,
                    deleted = false,
                ),
            ),
        )

        compose.setContent { GorumiApp(AppUiState(), {}, productState, productEvents::add) }

        compose.onNodeWithText("2026-11-29").assertIsDisplayed()
        compose.onNodeWithTag("daily_q1").assertIsDisplayed().assertIsEnabled().performClick()
        assertEquals(ProductEvent.OpenDaily("q1"), productEvents.last())
    }

    @Test fun serverSettingsButtonsAreHiddenWhenDisallowedAndVisibleWhenAllowed() {
        val state = mutableStateOf(
            ProductUiState(
                route = ProductRoute.LOGIN,
                allowServerSettings = false,
            ),
        )
        compose.setContent { GorumiApp(AppUiState(), {}, state.value, {}) }

        compose.onNodeWithTag("login_settings").assertDoesNotExist()
        compose.runOnIdle {
            state.value = state.value.copy(route = ProductRoute.ACCOUNT)
        }
        compose.onNodeWithTag("account_server_settings").assertDoesNotExist()

        compose.runOnIdle {
            state.value = state.value.copy(route = ProductRoute.LOGIN, allowServerSettings = true)
        }
        compose.onNodeWithTag("login_settings").performScrollTo().assertIsDisplayed()

        compose.runOnIdle {
            state.value = state.value.copy(route = ProductRoute.ACCOUNT, allowServerSettings = true)
        }
        compose.onNodeWithTag("account_server_settings").performScrollTo().assertIsDisplayed()
    }
}

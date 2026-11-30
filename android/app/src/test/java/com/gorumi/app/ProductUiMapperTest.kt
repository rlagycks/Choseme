package com.gorumi.app

import com.gorumi.app.ui.*
import com.gorumi.core.*
import org.junit.Assert.*
import org.junit.Test

class ProductUiMapperTest {
    @Test fun productProfileApplyToMapsAllFieldsAndPreservesUnrelatedState() {
        val base = ProductUiState(
            route = ProductRoute.MAIN,
            providers = listOf("google", "kakao"),
            googleEnabled = true,
        )
        val profile = ProductProfile(
            userId = "user-1",
            serverDate = "2026-11-30",
            pet = PetProfile(
                name = "고르미",
                temperament = "calm",
                stage = "child",
                score = 45,
                todayEarned = 6,
                dailyCap = 10,
                nextStageAt = 100,
                ageConfirmed = true,
                sharedTrainingConsent = true,
            ),
            initialQuestions = listOf(
                InitialQuestion(
                    id = "q1",
                    prompt = "주말에 선호하는 활동은?",
                    options = listOf(ChoiceOption("a", "집에서 쉬기"), ChoiceOption("b", "산책하기")),
                    answer = "a",
                    editable = false,
                    firstAnsweredDate = "2026-11-29",
                ),
            ),
        )

        val mapped = profile.applyTo(base)

        assertEquals(ProductRoute.MAIN, mapped.route)
        assertEquals(listOf("google", "kakao"), mapped.providers)
        assertTrue(mapped.googleEnabled)
        assertEquals("user-1", mapped.userId)
        assertEquals("2026-11-30", mapped.serverDate)
        assertEquals(PetUi("고르미", "calm", "child", 45, 6, 10, 100, true), mapped.pet)
        assertEquals(
            listOf(
                InitialQuestionUi(
                    id = "q1",
                    prompt = "주말에 선호하는 활동은?",
                    options = listOf(ChoiceUi("a", "집에서 쉬기"), ChoiceUi("b", "산책하기")),
                    answer = "a",
                    editable = false,
                    firstAnsweredDate = "2026-11-29",
                ),
            ),
            mapped.initialQuestions,
        )
    }

    @Test fun productProfileApplyToHandlesNullPet() {
        val base = ProductUiState(route = ProductRoute.ONBOARDING, pet = PetUi("기존", "calm", "baby", 1, 1))
        val profile = ProductProfile(userId = "user-2", serverDate = "2026-11-30", pet = null)

        val mapped = profile.applyTo(base)

        assertNull(mapped.pet)
        assertEquals("user-2", mapped.userId)
        assertEquals("2026-11-30", mapped.serverDate)
    }

    @Test fun dailyQuestionsApplyToUpdatesTodayCompletedOnlyWhenDateMatchesServerDate() {
        val initial = ProductUiState(todayCompleted = 2)
        val sameDay = DailyQuestions(
            serverDate = "2026-11-30",
            date = "2026-11-30",
            completed = 3,
            total = 3,
            questions = listOf(DailySummary("d1", "2026-11-30", "질문 1", completed = true)),
        )

        val updatedSameDay = sameDay.applyTo(initial)
        assertEquals(3, updatedSameDay.todayCompleted)
        assertEquals("2026-11-30", updatedSameDay.serverDate)
        assertEquals("2026-11-30", updatedSameDay.dailyDate)
        assertEquals(3, updatedSameDay.todayTotal)
        assertEquals(1, updatedSameDay.dailyQuestions.size)

        val otherDay = DailyQuestions(
            serverDate = "2026-11-30",
            date = "2026-11-29",
            completed = 1,
            total = 5,
            questions = listOf(DailySummary("d0", "2026-11-29", "어제 질문", completed = true)),
        )

        val updatedOtherDay = otherDay.applyTo(updatedSameDay)
        assertEquals(3, updatedOtherDay.todayCompleted)
        assertEquals("2026-11-30", updatedOtherDay.serverDate)
        assertEquals("2026-11-29", updatedOtherDay.dailyDate)
        assertEquals(5, updatedOtherDay.todayTotal)
        assertEquals(listOf(DailySummaryUi("d0", "2026-11-29", "어제 질문", completed = true)), updatedOtherDay.dailyQuestions)
    }

    @Test fun dailySummaryToUiMapsAllSixFields() {
        val summary = DailySummary(
            id = "daily-1",
            providedDate = "2026-11-30",
            prompt = "오늘 점심은?",
            completed = true,
            deleted = false,
            learningIncluded = false,
        )

        assertEquals(
            DailySummaryUi(
                id = "daily-1",
                providedDate = "2026-11-30",
                prompt = "오늘 점심은?",
                completed = true,
                deleted = false,
                learningIncluded = false,
            ),
            summary.toUi(),
        )
    }

    @Test fun dailyDetailToUiMapsPopulatedAndNullPetAnswer() {
        val populated = DailyDetail(
            id = "daily-1",
            providedDate = "2026-11-30",
            prompt = "오늘 저녁은?",
            options = listOf(ChoiceOption("o1", "우동"), ChoiceOption("o2", "비빔밥")),
            completed = true,
            deleted = false,
            learningIncluded = true,
            serverDate = "2026-11-30",
            petAnswer = PetAnswer("우동", "날씨가 쌀쌀해요", "gemini"),
            rating = "like",
            answer = "우동",
            ratingEditable = true,
            answerEditable = false,
            ratingNeedsConfirmation = false,
            answerNeedsConfirmation = true,
        )

        val mappedPopulated = populated.toUi()
        assertEquals("우동", mappedPopulated.petAnswer)
        assertEquals("날씨가 쌀쌀해요", mappedPopulated.petReason)
        assertEquals(listOf(ChoiceUi("o1", "우동"), ChoiceUi("o2", "비빔밥")), mappedPopulated.options)
        assertTrue(mappedPopulated.ratingEditable)
        assertFalse(mappedPopulated.answerEditable)
        assertFalse(mappedPopulated.ratingNeedsConfirmation)
        assertTrue(mappedPopulated.answerNeedsConfirmation)

        val unpopulated = populated.copy(petAnswer = null)
        val mappedNull = unpopulated.toUi()
        assertNull(mappedNull.petAnswer)
        assertEquals("", mappedNull.petReason)
    }

    @Test fun conversationFeedbackApplyToMapsRatingsChoiceAndLearningIncluded() {
        val base = ProductUiState(feedbackLoaded = false)
        val feedback = ConversationFeedback(
            ratings = mapOf("req-1" to "like", "req-2" to "neutral"),
            actualChoice = "우동",
            learningIncluded = false,
        )

        val mapped = feedback.applyTo(base)

        assertTrue(mapped.feedbackLoaded)
        assertEquals(mapOf("req-1" to "like", "req-2" to "neutral"), mapped.ratings)
        assertEquals("우동", mapped.actualChoice)
        assertFalse(mapped.conversationLearningIncluded)
    }

    @Test fun learnedTastesApplyToMapsTastesEvidenceAndCorrected() {
        val base = ProductUiState(tastesLoaded = false)
        val tastes = LearnedTastes(
            petTemperament = "calm",
            enoughEvidence = true,
            tastes = listOf(
                LearnedTaste(
                    key = "spicy",
                    label = "매운 음식을 피함",
                    evidence = listOf(
                        TasteEvidence("daily", "d1", "순한 메뉴 선택", "오늘 저녁은?", "우동"),
                    ),
                ),
            ),
            corrected = listOf(
                CorrectedTaste("sweet", "단 음식 선호", "2026-11-30"),
            ),
        )

        val mapped = tastes.applyTo(base)

        assertTrue(mapped.tastesLoaded)
        assertEquals(
            listOf(
                LearnedTasteUi(
                    key = "spicy",
                    label = "매운 음식을 피함",
                    evidence = listOf(TasteEvidenceUi("daily", "d1", "순한 메뉴 선택", "오늘 저녁은?", "우동")),
                ),
            ),
            mapped.learnedTastes,
        )
        assertEquals(listOf(CorrectedTasteUi("sweet", "단 음식 선호", "2026-11-30")), mapped.correctedTastes)
    }
}

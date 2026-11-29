package com.gorumi.app

import com.gorumi.app.ui.*
import com.gorumi.core.*

fun ProductProfile.applyTo(value: ProductUiState): ProductUiState = value.copy(
    userId = userId,
    serverDate = serverDate,
    pet = pet?.let { PetUi(it.name, it.temperament, it.stage, it.score, it.todayEarned, it.dailyCap, it.nextStageAt) },
    initialQuestions = initialQuestions.map { InitialQuestionUi(it.id, it.prompt, it.options.map { choice -> ChoiceUi(choice.id, choice.text) }, it.answer, it.editable, it.firstAnsweredDate) },
)
fun DailyQuestions.applyTo(value: ProductUiState): ProductUiState = value.copy(
    serverDate = serverDate, dailyDate = date,
    todayCompleted = if (date == serverDate) completed else value.todayCompleted,
    todayTotal = total, dailyQuestions = questions.map(DailySummary::toUi),
)
fun DailySummary.toUi() = DailySummaryUi(id, providedDate, prompt, completed, deleted, learningIncluded)
fun DailyDetail.toUi() = DailyDetailUi(id, providedDate, prompt, options.map { ChoiceUi(it.id, it.text) }, completed, deleted, learningIncluded, petAnswer?.text, petAnswer?.reason.orEmpty(), rating, answer, ratingEditable, answerEditable, ratingNeedsConfirmation, answerNeedsConfirmation)
fun ConversationFeedback.applyTo(value: ProductUiState): ProductUiState = value.copy(
    feedbackLoaded = true, ratings = ratings, actualChoice = actualChoice, conversationLearningIncluded = learningIncluded,
)

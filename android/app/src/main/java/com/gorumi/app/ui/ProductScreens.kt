package com.gorumi.app.ui

import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ColumnScope
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.WindowInsets
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.safeDrawing
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.selection.toggleable
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.ArrowBack
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.Checkbox
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Scaffold
import androidx.compose.material3.Surface
import androidx.compose.material3.Switch
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import com.gorumi.app.R

@Composable
internal fun ProductContent(state: ProductUiState, onEvent: (ProductEvent) -> Unit, onAppEvent: (AppEvent) -> Unit) {
    Scaffold(containerColor = Paper, contentWindowInsets = WindowInsets.safeDrawing) { padding ->
        Column(Modifier.fillMaxSize().padding(padding).imePadding()) {
            if (state.route !in setOf(ProductRoute.LOGIN, ProductRoute.STARTING, ProductRoute.ONBOARDING)) {
                Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
                    IconButton(onClick = { onEvent(ProductEvent.Back) }, modifier = Modifier.testTag("product_back")) {
                        Icon(Icons.AutoMirrored.Filled.ArrowBack, "뒤로")
                    }
                    Text(routeTitle(state.route), style = MaterialTheme.typography.titleLarge)
                }
            }
            if (state.route == ProductRoute.DAILY_LIST || state.route == ProductRoute.DAILY_HISTORY) {
                DailyListContent(state, onEvent, state.route == ProductRoute.DAILY_HISTORY, Modifier.weight(1f).fillMaxWidth())
            } else {
                Column(
                    Modifier.weight(1f).fillMaxWidth().verticalScroll(rememberScrollState()).padding(24.dp),
                    verticalArrangement = Arrangement.spacedBy(18.dp),
                ) {
                    ProductMessages(state, onEvent)
                    when (state.route) {
                        ProductRoute.STARTING -> {
                            PetImage(R.drawable.gorumi_egg, null, Modifier.height(220.dp).fillMaxWidth())
                            Text("함께한 이야기를 불러오고 있어요", style = MaterialTheme.typography.titleMedium)
                        }
                        ProductRoute.LOGIN -> LoginContent(state, onEvent, onAppEvent)
                        ProductRoute.ONBOARDING -> OnboardingContent(state, onEvent)
                        ProductRoute.DAILY_DETAIL -> DailyDetailContent(state, onEvent)
                        ProductRoute.INITIAL_QUESTIONS -> InitialContent(state, onEvent)
                        ProductRoute.TASTES -> TastesContent(state, onEvent)
                        ProductRoute.ACCOUNT -> AccountContent(state, onEvent, onAppEvent)
                        ProductRoute.DAILY_LIST, ProductRoute.DAILY_HISTORY, ProductRoute.MAIN -> Unit
                    }
                    Spacer(Modifier.height(12.dp))
                }
            }
        }
    }
}

@Composable
internal fun ProductMessages(state: ProductUiState, onEvent: (ProductEvent) -> Unit) {
    if (state.loading) LinearProgressIndicator(Modifier.fillMaxWidth().testTag("product_loading"))
    state.error?.let {
        SoftCard(color = MaterialTheme.colorScheme.errorContainer, modifier = Modifier.testTag("product_error")) {
            Text(it, style = MaterialTheme.typography.bodyLarge)
            TextButton(onClick = { onEvent(ProductEvent.Refresh) }, enabled = !state.loading, modifier = Modifier.testTag("product_retry")) { Text("다시 확인") }
        }
    }
    state.notice?.let { Text(it, color = QuietInk, style = MaterialTheme.typography.bodyMedium, modifier = Modifier.testTag("product_notice")) }
}

@Composable
private fun LoginContent(state: ProductUiState, onEvent: (ProductEvent) -> Unit, onAppEvent: (AppEvent) -> Unit) {
    Text("나의 작은 선택 친구", style = MaterialTheme.typography.labelLarge, color = QuietInk)
    Text("고르미와\n함께 골라요", style = MaterialTheme.typography.headlineLarge)
    PetImage(R.drawable.gorumi_egg, "아직 만나지 않은 청자빛 펫", Modifier.height(225.dp).fillMaxWidth())
    Text("로그인하면 나만의 펫과 나눈 이야기를 이어갈 수 있어요.", style = MaterialTheme.typography.bodyLarge)
    Button(
        onClick = { onEvent(ProductEvent.OAuth("google")) },
        enabled = state.googleEnabled && !state.loading,
        modifier = Modifier.fillMaxWidth().heightIn(min = 52.dp).testTag("login_google"),
    ) { Text("Google로 계속하기") }
    OutlinedButton(
        onClick = { onEvent(ProductEvent.OAuth("kakao")) },
        enabled = state.kakaoEnabled && !state.loading,
        modifier = Modifier.fillMaxWidth().heightIn(min = 52.dp).testTag("login_kakao"),
    ) { Text("카카오로 계속하기") }
    if (!state.googleEnabled || !state.kakaoEnabled) {
        Text("설정되지 않은 로그인 수단은 아직 사용할 수 없어요.", style = MaterialTheme.typography.bodyMedium, color = QuietInk)
    }
    if (state.developmentEnabled) {
        SoftCard(color = CeladonLight) {
            Text("로컬 개발 테스트", style = MaterialTheme.typography.titleMedium)
            Text("소셜 로그인과 구분된 테스트 계정으로 기능을 확인해요.", style = MaterialTheme.typography.bodyMedium, color = QuietInk)
            OutlinedButton(
                onClick = { onEvent(ProductEvent.DevLogin()) }, enabled = !state.loading,
                modifier = Modifier.fillMaxWidth().testTag("login_development"),
            ) { Text("로컬 테스트 계정으로 시작") }
        }
    }
    if (state.allowServerSettings) {
        TextButton(onClick = { onAppEvent(AppEvent.OpenSettings) }, modifier = Modifier.testTag("login_settings")) { Text("서버 연결 설정") }
    }
}

@Composable
private fun OnboardingContent(state: ProductUiState, onEvent: (ProductEvent) -> Unit) {
    val draft = state.onboarding
    fun update(value: OnboardingUi) = onEvent(ProductEvent.OnboardingDraftChanged(value))
    SmallLabel("${draft.step.coerceIn(0, 2) + 1} / 3 · 처음 만나는 고르미")
    when (draft.step) {
        0 -> {
            Text("어떤 친구를\n만나고 싶나요?", style = MaterialTheme.typography.headlineLarge)
            Text("고유 성격은 처음 정한 뒤 계속 유지돼요. 내 취향과 지금의 조건을 먼저 생각해요.", color = QuietInk)
            PetImage(R.drawable.gorumi_egg, null, Modifier.height(164.dp).fillMaxWidth())
            listOf(
                Triple("calm", "차분한 성격", "익숙하고 편안한 선택을 좋아해요."),
                Triple("curious", "호기심 많은 성격", "새로운 경험을 조금씩 찾아봐요."),
                Triple("practical", "실속 있는 성격", "시간과 수고를 아낄 방법을 찾아요."),
            ).forEach { (id, title, description) ->
                ChoiceCard(title, description, draft.temperament == id, !state.loading, "temperament_$id") { update(draft.copy(temperament = id)) }
            }
            Button(onClick = { update(draft.copy(step = 1)) }, enabled = draft.temperament.isNotEmpty() && !state.loading, modifier = Modifier.fillMaxWidth().testTag("onboarding_next")) { Text("이 친구와 함께하기") }
        }
        1 -> {
            Text("나를 조금\n알려줄래요?", style = MaterialTheme.typography.headlineLarge)
            Text("맞는 선택지가 없으면 건너뛰어도 괜찮아요. 처음 취향 질문은 나중에도 이어 답할 수 있어요.", color = QuietInk)
            if (state.initialQuestions.isEmpty() && !state.loading) Text("취향 질문을 아직 불러오지 못했어요. 건너뛰고 나중에 다시 볼 수 있어요.", color = QuietInk)
            state.initialQuestions.forEach { question ->
                SoftCard {
                    Text(question.prompt, style = MaterialTheme.typography.titleMedium)
                    question.options.forEach { option ->
                        ChoiceCard(option.text, null, draft.answers[question.id] == option.id, !state.loading, "onboarding_${question.id}_${option.id}") {
                            update(draft.copy(answers = draft.answers + (question.id to option.id)))
                        }
                    }
                    if (draft.answers.containsKey(question.id)) TextButton(onClick = { update(draft.copy(answers = draft.answers - question.id)) }, enabled = !state.loading) { Text("이 질문 건너뛰기") }
                }
            }
            Button(onClick = { update(draft.copy(step = 2)) }, enabled = !state.loading, modifier = Modifier.fillMaxWidth().testTag("onboarding_next")) { Text(if (draft.answers.isEmpty()) "지금은 건너뛰기" else "답한 내용으로 계속") }
            TextButton(onClick = { update(draft.copy(step = 0)) }, enabled = !state.loading) { Text("성격 다시 보기") }
        }
        else -> {
            Text("우리 친구의\n이름은 무엇인가요?", style = MaterialTheme.typography.headlineLarge)
            PetImage(R.drawable.gorumi_baby, "부화를 기다리는 고르미", Modifier.height(210.dp).fillMaxWidth())
            OutlinedTextField(
                value = draft.name, onValueChange = { update(draft.copy(name = it)) },
                label = { Text("펫 이름") }, singleLine = true, enabled = !state.loading,
                isError = draft.name.length > 20,
                supportingText = { Text("1~20자 · 이름은 나중에도 바꿀 수 있어요") },
                modifier = Modifier.fillMaxWidth().testTag("pet_name_input"),
            )
            Text("${temperamentLabel(draft.temperament)} · 선택한 취향 ${draft.answers.size}개", color = QuietInk)
            ConsentCheckRow(
                label = "만 14세 이상이에요 (필수)",
                checked = draft.ageConfirmed,
                enabled = !state.loading,
                tag = "onboarding_age_confirm",
            ) { update(draft.copy(ageConfirmed = it)) }
            ConsentCheckRow(
                label = "공용 모델 학습에 참여할게요 (선택 · 설정에서 언제든 철회)",
                checked = draft.sharedTrainingConsent,
                enabled = !state.loading,
                tag = "onboarding_training_consent",
            ) { update(draft.copy(sharedTrainingConsent = it)) }
            Button(
                onClick = { onEvent(ProductEvent.CreatePet(draft.name.trim(), draft.temperament, draft.answers, draft.ageConfirmed, draft.sharedTrainingConsent)) },
                enabled = !state.loading && draft.name.trim().length in 1..20 && draft.temperament.isNotEmpty() && draft.ageConfirmed,
                modifier = Modifier.fillMaxWidth().testTag("create_pet"),
            ) { Text("이름을 불러주고 만나기") }
            TextButton(onClick = { update(draft.copy(step = 1)) }, enabled = !state.loading) { Text("취향 답 다시 보기") }
        }
    }
}

@Composable
private fun DailyListContent(state: ProductUiState, onEvent: (ProductEvent) -> Unit, history: Boolean, modifier: Modifier = Modifier) {
    val questions = if (history) state.dailyHistory else state.dailyQuestions
    LazyColumn(
        modifier = modifier,
        contentPadding = PaddingValues(24.dp),
        verticalArrangement = Arrangement.spacedBy(18.dp),
    ) {
        if (state.loading || state.error != null || state.notice != null) {
            item {
                Column(verticalArrangement = Arrangement.spacedBy(18.dp)) {
                    ProductMessages(state, onEvent)
                }
            }
        }
        item {
            if (!history) {
                Column(verticalArrangement = Arrangement.spacedBy(18.dp)) {
                    Text("${state.dailyDate.ifBlank { state.serverDate }} · 한국 시간", style = MaterialTheme.typography.bodyMedium, color = QuietInk)
                    Text(state.todayCompleted?.let { "오늘 ${it}/${state.todayTotal} 완료" } ?: "완료 상태 확인 중", style = MaterialTheme.typography.headlineMedium, modifier = Modifier.testTag("daily_progress"))
                    Text("어떤 질문부터 답해도 좋아요. 펫의 답을 보고 나의 생각을 알려주세요.", color = QuietInk)
                }
            } else {
                Text("지난 질문도 다시 볼 수 있어요. 제공일이 지난 반응은 저장 이력에 따라 입력 범위가 달라요.", color = QuietInk)
            }
        }
        if (questions.isEmpty() && !state.loading && state.error == null) {
            item {
                Text(if (history) "아직 오늘의 질문 기록이 없어요." else "질문을 불러오려면 다시 확인해 주세요.", color = QuietInk)
            }
        }
        items(questions, key = { it.id }) { question ->
            Surface(
                onClick = { onEvent(ProductEvent.OpenDaily(question.id)) }, enabled = !question.deleted && !state.loading,
                shape = MaterialTheme.shapes.large, border = BorderStroke(1.dp, CardBorder),
                modifier = Modifier.fillMaxWidth().testTag("daily_${question.id}"),
            ) {
                Column(Modifier.padding(20.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                    if (history) Text(question.providedDate, style = MaterialTheme.typography.labelLarge, color = QuietInk)
                    Text(if (question.deleted) "삭제한 질문" else question.prompt, style = MaterialTheme.typography.titleMedium)
                    Text(
                        when { question.deleted -> "이 질문은 다시 생성되지 않아요"; question.completed -> "완료"; else -> "아직 반응 없음" },
                        color = QuietInk, style = MaterialTheme.typography.bodyMedium,
                    )
                    if (!question.deleted && !question.learningIncluded) Text("학습에서 제외됨", color = QuietInk, style = MaterialTheme.typography.labelLarge)
                }
            }
        }
        item { Spacer(Modifier.height(12.dp)) }
    }
}

@Composable
private fun DailyDetailContent(state: ProductUiState, onEvent: (ProductEvent) -> Unit) {
    val detail = state.dailyDetail ?: return
    var pendingKind by rememberSaveable(detail.id) { mutableStateOf<String?>(null) }
    var pendingValue by rememberSaveable(detail.id) { mutableStateOf<String?>(null) }
    var confirmManage by rememberSaveable(detail.id) { mutableStateOf<String?>(null) }
    fun save(kind: String, value: String?) {
        val needsConfirmation = if (kind == "rating") detail.ratingNeedsConfirmation else detail.answerNeedsConfirmation
        if (value != null && needsConfirmation) { pendingKind = kind; pendingValue = value }
        else onEvent(ProductEvent.SaveDailyReaction(kind, value))
    }
    Text("${detail.providedDate} · 한국 시간", style = MaterialTheme.typography.labelLarge, color = QuietInk)
    Text(detail.prompt, style = MaterialTheme.typography.headlineMedium)
    if (detail.deleted) {
        Text("삭제된 질문이에요. 원래 내용과 반응을 복구할 수 없어요.")
        return
    }
    if (!detail.learningIncluded) SmallLabel("내 펫 학습에서 제외됨")
    val answerReady = detail.petAnswer != null
    SoftCard(color = CeladonLight) {
        Text("${state.pet?.name ?: "펫"}의 답", style = MaterialTheme.typography.labelLarge)
        if (answerReady) {
            Text(detail.petAnswer.orEmpty(), style = MaterialTheme.typography.headlineMedium, modifier = Modifier.testTag("daily_pet_answer"))
            if (detail.petReason.isNotBlank()) Text(detail.petReason, color = QuietInk)
        } else {
            PetImage(R.drawable.gorumi_thinking, null, Modifier.size(96.dp).align(Alignment.CenterHorizontally))
            Text(if (state.loading) "고르미가 먼저 골라보고 있어요" else "펫의 답을 아직 불러오지 못했어요")
            if (!state.loading) OutlinedButton(onClick = { onEvent(ProductEvent.OpenDaily(detail.id)) }, modifier = Modifier.testTag("daily_open_retry")) { Text("펫의 답 다시 확인") }
        }
    }
    if (answerReady) {
        SoftCard {
            Text("펫의 답은 어땠나요?", style = MaterialTheme.typography.titleMedium)
            RatingButtons(detail.rating, !state.loading && (detail.ratingEditable || detail.ratingNeedsConfirmation), "daily_rating") { save("rating", it) }
            if (detail.rating != null && detail.ratingEditable && !detail.ratingNeedsConfirmation) TextButton(onClick = { save("rating", null) }, enabled = !state.loading, modifier = Modifier.testTag("daily_rating_clear")) { Text("평가 지우기") }
            if (!detail.ratingEditable && !detail.ratingNeedsConfirmation) Text("제공일이 지나 평가를 바꿀 수 없어요.", color = QuietInk, style = MaterialTheme.typography.bodyMedium)
        }
        SoftCard {
            Text("나는 무엇을 고를까요?", style = MaterialTheme.typography.titleMedium)
            Text("이 상황에서 고르고 싶은 답이에요. 실제로 했다는 기록과는 달라요.", style = MaterialTheme.typography.bodyMedium, color = QuietInk)
            if (detail.answerEditable || detail.answerNeedsConfirmation) {
                detail.options.forEach { option ->
                    ChoiceCard(option.text, null, state.dailyAnswerDraft == option.text, !state.loading, "daily_option_${option.id}") { onEvent(ProductEvent.DailyDraftChanged(option.text)) }
                }
                OutlinedTextField(
                    value = state.dailyAnswerDraft, onValueChange = { onEvent(ProductEvent.DailyDraftChanged(it)) },
                    enabled = !state.loading, label = { Text("내 답 · 직접 입력도 가능해요") }, minLines = 1, maxLines = 5,
                    isError = state.dailyAnswerDraft.length > 500,
                    supportingText = { Text("${state.dailyAnswerDraft.length} / 500자") },
                    modifier = Modifier.fillMaxWidth().testTag("daily_answer_input"),
                )
                Button(
                    onClick = { save("answer", state.dailyAnswerDraft.trim()) },
                    enabled = !state.loading && state.dailyAnswerDraft.trim().length in 1..500,
                    modifier = Modifier.fillMaxWidth().testTag("daily_answer_save"),
                ) { Text("내 답 저장") }
                detail.answer?.let { Text("저장된 답: $it", color = QuietInk, style = MaterialTheme.typography.bodyMedium) }
                if (detail.answer != null && detail.answerEditable && !detail.answerNeedsConfirmation) TextButton(onClick = { save("answer", null) }, enabled = !state.loading, modifier = Modifier.testTag("daily_answer_clear")) { Text("내 답 지우기") }
            } else {
                Text(detail.answer ?: "남긴 답이 없어요.", style = MaterialTheme.typography.bodyLarge)
                Text("제공일이 지나 내 답을 바꿀 수 없어요.", color = QuietInk, style = MaterialTheme.typography.bodyMedium)
            }
        }
    }
    OutlinedButton(onClick = { confirmManage = if (detail.learningIncluded) "exclude" else "include" }, enabled = !state.loading, modifier = Modifier.fillMaxWidth().testTag("daily_learning")) { Text(if (detail.learningIncluded) "내 펫 학습에서 제외" else "다시 학습에 포함") }
    TextButton(onClick = { confirmManage = "delete" }, enabled = !state.loading, modifier = Modifier.fillMaxWidth().testTag("daily_delete")) { Text("질문 기록 삭제", color = MaterialTheme.colorScheme.error) }
    if (pendingKind != null) {
        Confirmation(
            title = "지난 질문에 처음 답할까요?",
            message = "제공일이 지난 질문이라 저장한 뒤에는 이 반응을 수정하거나 지울 수 없어요. 질문 전체 삭제와 학습 제외는 가능해요.",
            confirm = "확인하고 저장", tag = "late_reaction_confirm",
            onDismiss = { pendingKind = null; pendingValue = null },
            onConfirm = { onEvent(ProductEvent.SaveDailyReaction(pendingKind!!, pendingValue, true)); pendingKind = null; pendingValue = null },
        )
    }
    confirmManage?.let { kind ->
        RecordConfirmation(kind, { confirmManage = null }) {
            confirmManage = null
            if (kind == "delete") onEvent(ProductEvent.DeleteDaily) else onEvent(ProductEvent.ToggleDailyLearning(kind == "include"))
        }
    }
}

@Composable
private fun InitialContent(state: ProductUiState, onEvent: (ProductEvent) -> Unit) {
    Text("처음 알려준 취향", style = MaterialTheme.typography.headlineMedium)
    Text("미응답 질문은 언제든 이어 답할 수 있어요. 처음 답한 한국 날짜 안에서만 바꾸거나 지울 수 있어요.", color = QuietInk)
    state.initialQuestions.forEach { question ->
        SoftCard(modifier = Modifier.testTag("initial_${question.id}")) {
            Text(question.prompt, style = MaterialTheme.typography.titleMedium)
            question.options.forEach { option ->
                ChoiceCard(option.text, null, question.answer == option.id, question.editable && !state.loading, "initial_${question.id}_${option.id}") { onEvent(ProductEvent.InitialAnswer(question.id, option.id)) }
            }
            if (question.editable && question.answer != null) TextButton(onClick = { onEvent(ProductEvent.InitialAnswer(question.id, null)) }, enabled = !state.loading, modifier = Modifier.testTag("initial_clear_${question.id}")) { Text("답 지우기") }
            if (!question.editable) Text("${question.firstAnsweredDate.orEmpty()}에 처음 답한 질문이에요. 지금은 조회만 가능해요.", style = MaterialTheme.typography.bodyMedium, color = QuietInk)
        }
    }
}

@Composable
private fun TastesContent(state: ProductUiState, onEvent: (ProductEvent) -> Unit) {
    var pendingKey by rememberSaveable { mutableStateOf<String?>(null) }
    var pendingLabel by rememberSaveable { mutableStateOf<String?>(null) }
    SoftCard(color = CeladonLight) {
        SmallLabel("고유 성격 · 계속 유지됨")
        Text(temperamentLabel(state.pet?.temperament.orEmpty()), style = MaterialTheme.typography.titleLarge)
        Text(
            "처음 정한 고유 성격은 바뀌지 않아요. 아래 배운 취향은 대화와 질문 기록에서 찾아낸 경향이며, 맞지 않으면 정정할 수 있어요.",
            color = QuietInk,
            style = MaterialTheme.typography.bodyMedium,
        )
    }
    if (state.loading && !state.tastesLoaded) {
        Text("배운 취향을 불러오고 있어요", color = QuietInk, modifier = Modifier.testTag("tastes_loading"))
    } else if (!state.loading && state.error == null && state.learnedTastes.isEmpty()) {
        SoftCard(modifier = Modifier.testTag("tastes_learning_empty")) {
            Text("아직 알아가는 중이에요", style = MaterialTheme.typography.titleMedium)
            Text("오늘의 질문과 대화가 조금 더 쌓이면 펫이 배운 취향과 근거를 보여줄게요.", color = QuietInk, style = MaterialTheme.typography.bodyMedium)
        }
    } else {
        state.learnedTastes.forEach { taste ->
            SoftCard(modifier = Modifier.testTag("learned_taste_${taste.key}")) {
                Text(taste.label, style = MaterialTheme.typography.titleLarge)
                taste.evidence.forEach { ev ->
                    SoftCard(color = Paper) {
                        Text(ev.meaning, style = MaterialTheme.typography.titleMedium)
                        if (ev.question.isNotBlank()) Text(ev.question, style = MaterialTheme.typography.bodyMedium, color = QuietInk)
                        if (ev.detail.isNotBlank()) Text(ev.detail, style = MaterialTheme.typography.bodyMedium)
                    }
                }
                OutlinedButton(
                    onClick = { pendingKey = taste.key; pendingLabel = taste.label },
                    enabled = !state.loading,
                    modifier = Modifier.fillMaxWidth().testTag("correct_taste_${taste.key}"),
                ) { Text("이 취향은 아니에요") }
            }
        }
    }
    if (state.correctedTastes.isNotEmpty()) {
        Text("정정한 취향", style = MaterialTheme.typography.headlineMedium)
        state.correctedTastes.forEach { item ->
            SoftCard(modifier = Modifier.testTag("corrected_taste_${item.key}")) {
                Text(item.label, style = MaterialTheme.typography.titleMedium)
                Text("정정일 · ${item.correctedAt}", style = MaterialTheme.typography.bodyMedium, color = QuietInk)
                OutlinedButton(
                    onClick = { onEvent(ProductEvent.RestoreTaste(item.key)) },
                    enabled = !state.loading,
                    modifier = Modifier.fillMaxWidth().testTag("restore_taste_${item.key}"),
                ) { Text("다시 허용") }
            }
        }
    }
    if (pendingKey != null && pendingLabel != null) {
        val key = pendingKey!!
        val label = pendingLabel!!
        Confirmation(
            title = "이 취향을 정정할까요?",
            message = "‘$label’ 경향을 펫이 배운 취향에서 제외해요. 언제든 아래에서 다시 허용할 수 있어요.",
            confirm = "정정하기",
            tag = "taste_correct_confirm",
            onDismiss = { pendingKey = null; pendingLabel = null },
        ) {
            pendingKey = null
            pendingLabel = null
            onEvent(ProductEvent.CorrectTaste(key, label))
        }
    }
}

@Composable
private fun AccountContent(state: ProductUiState, onEvent: (ProductEvent) -> Unit, onAppEvent: (AppEvent) -> Unit) {
    var unlink by rememberSaveable { mutableStateOf<String?>(null) }
    var confirmDelete by rememberSaveable { mutableStateOf(false) }
    var confirmLogout by rememberSaveable { mutableStateOf(false) }
    state.pet?.let { pet ->
        SoftCard {
            Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(12.dp)) {
                Column(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(4.dp)) {
                    Text("공용 모델 학습 참여", style = MaterialTheme.typography.titleMedium)
                    Text(if (pet.sharedTrainingConsent) "참여 중" else "참여하지 않음", color = QuietInk, style = MaterialTheme.typography.bodyMedium)
                }
                Switch(
                    checked = pet.sharedTrainingConsent,
                    onCheckedChange = { onEvent(ProductEvent.UpdateConsent(!pet.sharedTrainingConsent)) },
                    enabled = !state.loading,
                    modifier = Modifier.testTag("account_training_consent"),
                )
            }
            Text(
                "동의를 철회해도 내 펫의 행동, 성격, 성장 점수에는 전혀 영향을 주지 않아요.",
                color = QuietInk,
                style = MaterialTheme.typography.bodyMedium,
            )
        }
    }
    Text("로그인 수단", style = MaterialTheme.typography.headlineMedium)
    Text("연결된 수단으로 같은 펫과 기록을 이어가요. 다른 계정에 연결된 수단은 합치지 않아요.", color = QuietInk)
    listOf("google", "kakao").forEach { provider ->
        val connected = provider in state.providers
        val available = if (provider == "google") state.googleEnabled else state.kakaoEnabled
        SoftCard {
            Text(providerLabel(provider), style = MaterialTheme.typography.titleMedium)
            Text(if (connected) "연결됨" else if (available) "연결되지 않음" else "서비스 설정 후 연결할 수 있어요", color = QuietInk)
            if (connected) {
                val proof = state.providers.firstOrNull { it != provider && it in setOf("google", "kakao") }
                TextButton(onClick = { unlink = provider }, enabled = !state.loading && proof != null, modifier = Modifier.testTag("unlink_$provider")) { Text("연결 해제") }
                if (proof == null) Text("마지막 로그인 수단은 해제할 수 없어요.", style = MaterialTheme.typography.bodyMedium, color = QuietInk)
            } else {
                OutlinedButton(onClick = { onEvent(ProductEvent.OAuth(provider, "link")) }, enabled = !state.loading && available, modifier = Modifier.testTag("link_$provider")) { Text("${providerLabel(provider)} 연결") }
            }
        }
    }
    if ("development" in state.providers) Text("로컬 개발 테스트 계정이에요. 소셜 계정의 데이터와 분리돼요.", color = QuietInk)
    OutlinedButton(onClick = { confirmLogout = true }, enabled = !state.loading, modifier = Modifier.fillMaxWidth().testTag("logout")) { Text("로그아웃") }
    if (state.allowServerSettings) {
        TextButton(onClick = { onAppEvent(AppEvent.OpenSettings) }, modifier = Modifier.fillMaxWidth().testTag("account_server_settings")) { Text("서버 연결 설정") }
    }
    val deleteProvider = state.providers.firstOrNull { it == "google" || it == "kakao" }
    TextButton(onClick = { confirmDelete = true }, enabled = !state.loading && deleteProvider != null, modifier = Modifier.fillMaxWidth().testTag("delete_account")) { Text("계정 탈퇴", color = MaterialTheme.colorScheme.error) }
    if (deleteProvider == null) Text("계정 탈퇴에는 연결된 소셜 로그인 수단의 본인 확인이 필요해요.", color = QuietInk, style = MaterialTheme.typography.bodyMedium)
    if (confirmLogout) Confirmation("로그아웃할까요?", "이 기기의 로그인이 종료돼요. 서버의 펫과 기록은 유지돼요.", "로그아웃", "logout_confirm", { confirmLogout = false }) { confirmLogout = false; onEvent(ProductEvent.Logout) }
    unlink?.let { provider ->
        val proof = state.providers.firstOrNull { it != provider && it in setOf("google", "kakao") }
        Confirmation("${providerLabel(provider)} 연결을 해제할까요?", "남은 로그인 수단으로 본인을 확인해요. 펫과 기록은 유지되고 해제한 수단의 세션은 종료돼요.", "본인 확인 후 해제", "unlink_confirm", { unlink = null }) {
            unlink = null
            if (proof != null) onEvent(ProductEvent.OAuth(proof, "unlink", provider))
        }
    }
    if (confirmDelete && deleteProvider != null) Confirmation("계정을 탈퇴할까요?", "펫, 성격, 성장, 질문과 반응 기록을 모두 삭제해요. 복구할 수 없으며 같은 소셜 계정으로 다시 가입해도 이전 기록은 돌아오지 않아요. 다음 단계에서 본인을 확인해요.", "본인 확인 후 탈퇴", "delete_account_confirm", { confirmDelete = false }) { confirmDelete = false; onEvent(ProductEvent.OAuth(deleteProvider, "delete")) }
}

@Composable
internal fun PetGrowthCard(pet: PetUi, loading: Boolean, onEvent: (ProductEvent) -> Unit) {
    var rename by rememberSaveable { mutableStateOf(false) }
    var name by rememberSaveable(pet.name) { mutableStateOf(pet.name) }
    var submitted by rememberSaveable { mutableStateOf<String?>(null) }
    LaunchedEffect(pet.name) { if (submitted == pet.name) { rename = false; submitted = null } }
    SoftCard(color = CeladonLight) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            PetImage(stageResource(pet.stage), null, Modifier.size(98.dp))
            Column(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(5.dp)) {
                Text(pet.name, style = MaterialTheme.typography.titleLarge, modifier = Modifier.testTag("pet_name"))
                Text(temperamentLabel(pet.temperament), color = QuietInk)
                TextButton(onClick = { name = pet.name; rename = true }, enabled = !loading, modifier = Modifier.testTag("rename_pet")) { Text("이름 변경") }
            }
        }
        Text("${stageLabel(pet.stage)} · ${pet.score}점", style = MaterialTheme.typography.headlineMedium, modifier = Modifier.testTag("pet_growth"))
        val stageProgress = when (pet.stage) {
            "baby" -> (pet.score.toFloat() / 30f).coerceIn(0f, 1f)
            "child" -> ((pet.score - 30).toFloat() / 70f).coerceIn(0f, 1f)
            else -> 1f
        }
        LinearProgressIndicator(
            progress = { stageProgress },
            modifier = Modifier.fillMaxWidth().height(8.dp).clip(CircleShape).testTag("pet_growth_bar"),
            trackColor = Color.White,
        )
        pet.nextStageAt?.let { Text("다음 단계까지 ${(it - pet.score).coerceAtLeast(0)}점", color = QuietInk) }
        Text("오늘 받은 성장 ${pet.todayEarned}/${pet.dailyCap}", style = MaterialTheme.typography.titleMedium, modifier = Modifier.testTag("growth_daily_cap"))
        LinearProgressIndicator(
            progress = { (pet.todayEarned.toFloat() / pet.dailyCap.coerceAtLeast(1)).coerceIn(0f, 1f) },
            modifier = Modifier.fillMaxWidth().height(6.dp).clip(CircleShape).testTag("growth_daily_cap_bar"),
            trackColor = Color.White,
        )
        Text("한국 시간 자정에 새 한도가 열려요. 한도를 채워도 질문과 취향 기록은 계속할 수 있어요.", style = MaterialTheme.typography.bodyMedium, color = QuietInk)
    }
    if (rename) AlertDialog(
        onDismissRequest = { if (!loading) rename = false }, title = { Text("이름 변경") },
        text = { OutlinedTextField(value = name, onValueChange = { name = it }, enabled = !loading, singleLine = true, label = { Text("펫 이름") }, isError = name.length > 20, modifier = Modifier.testTag("rename_pet_input")) },
        confirmButton = { TextButton(onClick = { submitted = name.trim(); onEvent(ProductEvent.RenamePet(name.trim())) }, enabled = !loading && name.trim().length in 1..20, modifier = Modifier.testTag("rename_pet_save")) { Text("저장") } },
        dismissButton = { TextButton(onClick = { rename = false }, enabled = !loading) { Text("취소") } },
    )
}

@Composable
internal fun AskFeedback(state: ProductUiState, onEvent: (ProductEvent) -> Unit) {
    if (state.currentConversationId == null || !state.feedbackLoaded) return
    var confirmManage by rememberSaveable(state.currentConversationId) { mutableStateOf<String?>(null) }
    SoftCard {
        Text("실제로 무엇을 골랐나요?", style = MaterialTheme.typography.titleMedium)
        Text("내가 한 선택을 직접 남겨 주세요. 추천받은 답을 자동으로 기록하지 않아요.", style = MaterialTheme.typography.bodyMedium, color = QuietInk)
        OutlinedTextField(value = state.actualChoiceDraft, onValueChange = { onEvent(ProductEvent.ActualChoiceDraftChanged(it)) }, enabled = !state.loading, label = { Text("실제 선택") }, maxLines = 4, isError = state.actualChoiceDraft.length > 500, modifier = Modifier.fillMaxWidth().testTag("actual_choice_input"))
        Button(onClick = { onEvent(ProductEvent.ActualChoice(state.actualChoiceDraft.trim())) }, enabled = !state.loading && state.actualChoiceDraft.trim().length in 1..500, modifier = Modifier.fillMaxWidth().testTag("actual_choice_save")) { Text("실제 선택 저장") }
        state.actualChoice?.let {
            Text("저장된 선택: $it", color = QuietInk, style = MaterialTheme.typography.bodyMedium)
            TextButton(onClick = { onEvent(ProductEvent.ActualChoice(null)) }, enabled = !state.loading, modifier = Modifier.testTag("actual_choice_clear")) { Text("실제 선택 지우기") }
        }
    }
    if (!state.conversationLearningIncluded) SmallLabel("이 대화는 학습에서 제외됨")
    OutlinedButton(onClick = { confirmManage = if (state.conversationLearningIncluded) "exclude" else "include" }, enabled = !state.loading, modifier = Modifier.fillMaxWidth().testTag("conversation_learning")) { Text(if (state.conversationLearningIncluded) "이 대화를 학습에서 제외" else "다시 학습에 포함") }
    TextButton(onClick = { confirmManage = "delete" }, enabled = !state.loading, modifier = Modifier.fillMaxWidth().testTag("conversation_delete")) { Text("대화 기록 삭제", color = MaterialTheme.colorScheme.error) }
    confirmManage?.let { kind ->
        RecordConfirmation(kind, { confirmManage = null }) {
            confirmManage = null
            if (kind == "delete") onEvent(ProductEvent.DeleteConversation) else onEvent(ProductEvent.ToggleConversationLearning(kind == "include"))
        }
    }
}

@Composable
internal fun AskRating(state: ProductUiState, jobId: String, onEvent: (ProductEvent) -> Unit) {
    if (!state.feedbackLoaded) return
    Text("이 추천은 어땠나요?", style = MaterialTheme.typography.titleMedium)
    RatingButtons(state.ratings[jobId], !state.loading, "ask_rating_$jobId") { onEvent(ProductEvent.RateRecommendation(jobId, it)) }
    if (state.ratings[jobId] != null) TextButton(onClick = { onEvent(ProductEvent.RateRecommendation(jobId, null)) }, enabled = !state.loading, modifier = Modifier.testTag("ask_rating_clear_$jobId")) { Text("평가 지우기") }
}

@Composable
internal fun RatingButtons(selected: String?, enabled: Boolean, tag: String, onSelect: (String) -> Unit) {
    Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(5.dp)) {
        listOf("like" to "좋아요", "neutral" to "보통이에요", "dislike" to "아쉬워요").forEach { (value, text) ->
            Surface(
                onClick = { onSelect(value) }, enabled = enabled,
                shape = MaterialTheme.shapes.medium,
                color = if (selected == value) CeladonLight else MaterialTheme.colorScheme.surface,
                border = BorderStroke(if (selected == value) 2.dp else 1.dp, if (selected == value) MaterialTheme.colorScheme.primary else CardBorder),
                modifier = Modifier.weight(1f).heightIn(min = 52.dp).testTag("${tag}_$value"),
            ) { Box(Modifier.padding(horizontal = 4.dp, vertical = 12.dp), contentAlignment = Alignment.Center) { Text(text, style = MaterialTheme.typography.labelLarge, textAlign = TextAlign.Center) } }
        }
    }
}

@Composable
private fun ConsentCheckRow(label: String, checked: Boolean, enabled: Boolean, tag: String, onCheckedChange: (Boolean) -> Unit) {
    Surface(
        shape = MaterialTheme.shapes.medium,
        color = if (checked) CeladonLight else MaterialTheme.colorScheme.surface,
        border = BorderStroke(1.dp, if (checked) MaterialTheme.colorScheme.primary else CardBorder),
        modifier = Modifier
            .fillMaxWidth()
            .clip(MaterialTheme.shapes.medium)
            .toggleable(value = checked, enabled = enabled, role = Role.Checkbox, onValueChange = onCheckedChange)
            .testTag(tag),
    ) {
        Row(
            Modifier.padding(horizontal = 14.dp, vertical = 12.dp),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.spacedBy(10.dp),
        ) {
            Checkbox(checked = checked, onCheckedChange = null, enabled = enabled)
            Text(label, style = MaterialTheme.typography.bodyMedium, modifier = Modifier.weight(1f))
        }
    }
}

@Composable
private fun ChoiceCard(title: String, description: String?, selected: Boolean, enabled: Boolean, tag: String, onClick: () -> Unit) {
    Surface(
        onClick = onClick, enabled = enabled, shape = MaterialTheme.shapes.large,
        color = if (selected) CeladonLight else MaterialTheme.colorScheme.surface,
        border = BorderStroke(if (selected) 2.dp else 1.dp, if (selected) MaterialTheme.colorScheme.primary else CardBorder),
        modifier = Modifier.fillMaxWidth().testTag(tag),
    ) {
        Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(5.dp)) {
            Text(if (selected) "✓ $title" else title, style = MaterialTheme.typography.titleMedium)
            description?.let { Text(it, color = QuietInk, style = MaterialTheme.typography.bodyMedium) }
        }
    }
}

@Composable
private fun RecordConfirmation(kind: String, onDismiss: () -> Unit, onConfirm: () -> Unit) {
    Confirmation(
        when (kind) { "delete" -> "기록을 삭제할까요?"; "exclude" -> "학습에서 제외할까요?"; else -> "다시 학습에 포함할까요?" },
        when (kind) {
            "delete" -> "질문과 답, 반응을 함께 삭제하고 이 기록으로 실제 받은 성장 점수를 회수해요. 단계가 바뀔 수 있으며 삭제한 내용은 복구할 수 없어요."
            "exclude" -> "기록은 남겨 두고 취향 학습에서 제외해요. 이 기록으로 실제 받은 성장 점수를 회수해 단계가 바뀔 수 있어요. 오늘 사용한 한도는 다시 열리지 않아요."
            else -> "현재 기록을 다시 학습에 사용해요. 이전에 받은 점수는 복원하지만 한도로 받지 못했던 점수를 이월해 주지는 않아요."
        },
        when (kind) { "delete" -> "기록 삭제"; "exclude" -> "학습에서 제외"; else -> "다시 포함" },
        "record_confirm", onDismiss, onConfirm,
    )
}

@Composable
private fun Confirmation(title: String, message: String, confirm: String, tag: String, onDismiss: () -> Unit, onConfirm: () -> Unit) {
    AlertDialog(onDismissRequest = onDismiss, title = { Text(title) }, text = { Text(message) }, confirmButton = { TextButton(onClick = onConfirm, modifier = Modifier.testTag(tag)) { Text(confirm) } }, dismissButton = { TextButton(onClick = onDismiss) { Text("취소") } })
}

internal fun stageResource(stage: String) = when (stage) { "baby" -> R.drawable.gorumi_baby; "adult" -> R.drawable.gorumi_adult; else -> R.drawable.gorumi_neutral }
internal fun stageLabel(stage: String) = when (stage) { "baby" -> "아기"; "child" -> "어린이"; "adult" -> "어른"; else -> "단계 확인 중" }
internal fun temperamentLabel(value: String) = when (value) { "calm" -> "차분한 성격"; "curious" -> "호기심 많은 성격"; "practical" -> "실속 있는 성격"; else -> "성격 확인 중" }
private fun providerLabel(value: String) = if (value == "google") "Google" else "카카오"
private fun routeTitle(route: ProductRoute) = when (route) { ProductRoute.DAILY_LIST, ProductRoute.DAILY_DETAIL -> "오늘의 질문"; ProductRoute.DAILY_HISTORY -> "질문 기록"; ProductRoute.INITIAL_QUESTIONS -> "처음 취향 질문"; ProductRoute.TASTES -> "배운 취향"; ProductRoute.ACCOUNT -> "계정과 설정"; else -> "고르미" }

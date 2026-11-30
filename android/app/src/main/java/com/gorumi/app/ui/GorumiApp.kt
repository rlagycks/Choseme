package com.gorumi.app.ui

import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ColumnScope
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.WindowInsets
import androidx.compose.foundation.layout.consumeWindowInsets
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.ime
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.safeDrawing
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.Send
import androidx.compose.material.icons.filled.Home
import androidx.compose.material.icons.filled.KeyboardArrowDown
import androidx.compose.material.icons.filled.KeyboardArrowRight
import androidx.compose.material.icons.filled.KeyboardArrowUp
import androidx.compose.material.icons.filled.Person
import androidx.compose.material.icons.filled.Refresh
import androidx.compose.material.icons.filled.Settings
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.NavigationBar
import androidx.compose.material3.NavigationBarItem
import androidx.compose.material3.NavigationBarItemDefaults
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.OutlinedTextFieldDefaults
import androidx.compose.material3.Scaffold
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.focus.FocusRequester
import androidx.compose.ui.focus.focusRequester
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.platform.LocalFocusManager
import androidx.compose.ui.platform.LocalSoftwareKeyboardController
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import com.gorumi.app.R

/** Stateless application surface. All business actions are handled by the owner. */
@Composable
fun GorumiApp(
    state: AppUiState,
    onEvent: (AppEvent) -> Unit,
    product: ProductUiState? = null,
    onProductEvent: (ProductEvent) -> Unit = {},
) {
    GorumiTheme {
        if (product != null && product.route != ProductRoute.MAIN) {
            ProductContent(product, onProductEvent, onEvent)
            return@GorumiTheme
        }
        val keyboardVisible = WindowInsets.ime.getBottom(LocalDensity.current) > 0
        Scaffold(
            modifier = Modifier.fillMaxSize().testTag("gorumi_app"),
            containerColor = Paper,
            contentWindowInsets = WindowInsets.safeDrawing,
            bottomBar = {
                if (!keyboardVisible) {
                    NavigationBar(containerColor = Color.White, tonalElevation = 0.dp) {
                        listOf(
                            Triple(AppTab.HOME, "홈", Icons.Default.Home),
                            Triple(AppTab.ASK, "물어보기", Icons.AutoMirrored.Filled.Send),
                            Triple(AppTab.PET, "내 펫", Icons.Default.Person),
                        ).forEach { (tab, label, icon) ->
                            NavigationBarItem(
                                selected = state.tab == tab,
                                onClick = { onEvent(AppEvent.SelectTab(tab)) },
                                icon = { Icon(icon, contentDescription = null) },
                                label = { Text(label) },
                                modifier = Modifier.testTag("nav_${tab.name.lowercase()}"),
                                colors = NavigationBarItemDefaults.colors(indicatorColor = CeladonLight),
                            )
                        }
                    }
                }
            },
        ) { padding ->
            Box(
                Modifier.fillMaxSize().padding(padding).consumeWindowInsets(padding).imePadding(),
            ) {
                when (state.tab) {
                    AppTab.HOME -> HomeScreen(onEvent, product, onProductEvent)
                    AppTab.ASK -> AskScreen(state, onEvent, product, onProductEvent)
                    AppTab.PET -> PetScreen(state, onEvent, product, onProductEvent)
                }
            }
        }
    }
}

@Composable
internal fun ScreenHeader(title: String, onSettings: (() -> Unit)? = null, action: @Composable (() -> Unit)? = null) {
    Row(
        Modifier.fillMaxWidth().padding(start = 24.dp, end = 12.dp, top = 8.dp, bottom = 8.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Text(title, style = MaterialTheme.typography.titleLarge, modifier = Modifier.weight(1f))
        action?.invoke()
        if (onSettings != null) {
            IconButton(onClick = onSettings, modifier = Modifier.testTag("open_settings")) {
                Icon(Icons.Default.Settings, contentDescription = "연결 설정", tint = QuietInk)
            }
        }
    }
}

@Composable
private fun HomeScreen(onEvent: (AppEvent) -> Unit, product: ProductUiState?, onProductEvent: (ProductEvent) -> Unit) {
    Column(Modifier.fillMaxSize().verticalScroll(rememberScrollState())) {
        ScreenHeader("고르미", onSettings = { if (product == null) onEvent(AppEvent.OpenSettings) else onProductEvent(ProductEvent.OpenAccount) })
        Column(Modifier.padding(horizontal = 24.dp), verticalArrangement = Arrangement.spacedBy(20.dp)) {
            if (product != null) ProductMessages(product, onProductEvent)
            Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                Text("오늘은 무엇을\n골라볼까요?", style = MaterialTheme.typography.headlineLarge)
                Text("작은 고민도 함께 나눠요.", style = MaterialTheme.typography.bodyLarge, color = QuietInk)
            }
            Box(
                Modifier.fillMaxWidth().clip(RoundedCornerShape(32.dp))
                    .background(Brush.verticalGradient(listOf(Color(0xFFE4EEE4), Color(0xFFF0F3E9))))
                    .clickable { onEvent(AppEvent.SelectTab(AppTab.PET)) }
                    .padding(18.dp),
                contentAlignment = Alignment.Center,
            ) {
                Column(horizontalAlignment = Alignment.CenterHorizontally) {
                    PetImage(product?.pet?.let { stageResource(it.stage) } ?: if (product == null) R.drawable.gorumi_neutral else R.drawable.gorumi_egg, "청자빛 펫", Modifier.height(224.dp).fillMaxWidth())
                    Text(product?.pet?.name ?: if (product == null) "고르미" else "펫을 불러오는 중", style = MaterialTheme.typography.titleMedium)
                    Text(
                        product?.pet?.let { "${stageLabel(it.stage)} · 자세히 보기 >" } ?: "함께 고르는 친구",
                        style = MaterialTheme.typography.bodyMedium,
                        color = QuietInk,
                    )
                }
            }
            Button(
                onClick = { onEvent(AppEvent.SelectTab(AppTab.ASK)) },
                modifier = Modifier.fillMaxWidth().heightIn(min = 56.dp).testTag("home_ask"),
                shape = RoundedCornerShape(18.dp),
            ) {
                Text("${product?.pet?.name ?: "고르미"}에게 물어보기", style = MaterialTheme.typography.titleMedium)
                Spacer(Modifier.width(12.dp))
                Icon(Icons.AutoMirrored.Filled.Send, contentDescription = null, modifier = Modifier.size(19.dp))
            }
            SoftCard(modifier = if (product != null) Modifier.clickable { onProductEvent(ProductEvent.OpenDailyList) }.testTag("home_daily") else Modifier) {
                Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
                    Text("오늘의 질문", style = MaterialTheme.typography.titleMedium, modifier = Modifier.weight(1f))
                    SmallLabel(if (product == null) "준비 중" else product.todayCompleted?.let { "$it/${product.todayTotal}" } ?: "확인 중")
                }
                Text(if (product == null) "지금은 물어보기로 함께 골라봐요." else if (product.todayCompleted == product.todayTotal) "오늘 질문 완료 · 남긴 이야기를 다시 볼까요?" else "펫의 답을 보고 나의 생각을 알려주세요.", style = MaterialTheme.typography.bodyMedium, color = QuietInk)
            }
            Text(
                "음식과 여가부터, 후보가 있다면 다른 고민도.",
                style = MaterialTheme.typography.bodyMedium,
                color = QuietInk,
                textAlign = TextAlign.Center,
                modifier = Modifier.fillMaxWidth().padding(bottom = 24.dp),
            )
        }
    }
}

@Composable
private fun AskScreen(state: AppUiState, onEvent: (AppEvent) -> Unit, product: ProductUiState?, onProductEvent: (ProductEvent) -> Unit) {
    var historyExpanded by rememberSaveable(state.conversationTitle) { mutableStateOf(false) }
    var confirmNewQuestion by rememberSaveable { mutableStateOf(false) }
    val inputFocus = remember { FocusRequester() }
    val focusManager = LocalFocusManager.current
    val keyboard = LocalSoftwareKeyboardController.current
    fun submit() {
        if (!state.isBusy && state.canSubmit && state.draft.isNotBlank() && state.draft.length <= 2000) {
            focusManager.clearFocus()
            keyboard?.hide()
            onEvent(AppEvent.Submit)
        }
    }
    Column(Modifier.fillMaxSize()) {
        ScreenHeader("물어보기", action = {
            TextButton(
                enabled = !state.isBusy && state.canSubmit,
                onClick = {
                    if (state.draft.isNotBlank()) confirmNewQuestion = true else onEvent(AppEvent.NewQuestion)
                },
                modifier = Modifier.testTag("new_question"),
            ) { Text("새 질문") }
        })
        Column(
            Modifier.weight(1f).fillMaxWidth().verticalScroll(rememberScrollState()).padding(horizontal = 24.dp),
            verticalArrangement = Arrangement.spacedBy(16.dp),
        ) {
            if (product != null) ProductMessages(product, onProductEvent)
            if (state.conversationTitle.isNotBlank()) {
                Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
                    Text("지금의 고민", style = MaterialTheme.typography.labelLarge, color = QuietInk)
                    Text(state.conversationTitle, style = MaterialTheme.typography.titleMedium, maxLines = 4, overflow = TextOverflow.Ellipsis)
                }
            }
            when {
                state.errorMessage != null || state.status == "failed" -> {
                    SoftCard(color = MaterialTheme.colorScheme.errorContainer) {
                        Text("잠깐, 다시 확인해 볼게요", style = MaterialTheme.typography.titleMedium)
                        Text(state.errorMessage ?: "추천을 마무리하지 못했어요.", style = MaterialTheme.typography.bodyLarge)
                        if (state.canRetry) {
                            OutlinedButton(
                                onClick = { onEvent(AppEvent.Retry) },
                                enabled = !state.isBusy,
                                modifier = Modifier.testTag("retry"),
                            ) { Text("다시 시도") }
                        }
                    }
                }
                state.isBusy || state.status in setOf("queued", "running", "submitting", "recovering") -> WorkingCard(state.status)
                state.status == "succeeded" && state.recommendation != null -> {
                    RecommendationCard(state.recommendation, previous = false) {
                        OutlinedButton(
                            onClick = { onEvent(AppEvent.Another) },
                            enabled = !state.isBusy && state.canSubmit,
                            modifier = Modifier.fillMaxWidth().heightIn(min = 50.dp).testTag("ask_another"),
                            shape = RoundedCornerShape(16.dp),
                            border = BorderStroke(1.dp, Celadon),
                        ) {
                            Icon(Icons.Default.Refresh, contentDescription = null, modifier = Modifier.size(19.dp))
                            Spacer(Modifier.width(8.dp))
                            Text("다른 추천")
                        }
                        if (product != null) product.currentRequestId?.let { AskRating(product, it, onProductEvent) }
                    }
                }
                state.status in setOf("needs_candidates", "needs_clarification", "no_candidates") -> {
                    SoftCard {
                        SmallLabel(
                            when (state.status) {
                                "needs_candidates" -> "후보를 기다리고 있어요"
                                "no_candidates" -> "새 후보가 필요해요"
                                else -> "조금만 더 알려주세요"
                            },
                        )
                        PetImage(R.drawable.gorumi_thinking, null, Modifier.size(88.dp).align(Alignment.CenterHorizontally))
                        Text(state.reply, style = MaterialTheme.typography.titleMedium)
                        if (state.status == "needs_candidates") {
                            Text("예: 책, 머그컵, 꽃\n최대 10개 후보를 쉼표로 나눠 적어 주세요.", style = MaterialTheme.typography.bodyMedium, color = QuietInk)
                        }
                        if (state.canSkip) {
                            TextButton(onClick = { onEvent(AppEvent.Skip) }, modifier = Modifier.testTag("skip_clarification")) {
                                Text("그냥 추천해 줘")
                            }
                        }
                        if (state.status == "no_candidates") {
                            if (state.history.isNotEmpty()) {
                                TextButton(onClick = { historyExpanded = true }) { Text("이전 추천 보기") }
                            }
                            OutlinedButton(onClick = { inputFocus.requestFocus(); keyboard?.show() }) {
                                Text("후보·조건 바꾸기")
                            }
                        }
                    }
                }
                else -> EmptyAsk(onEvent)
            }
            if (state.previousRecommendation != null && (state.status != "succeeded" || state.errorMessage != null || state.isBusy)) {
                RecommendationCard(state.previousRecommendation, previous = true)
            }
            if (state.history.isNotEmpty()) {
                TextButton(
                    onClick = { historyExpanded = !historyExpanded },
                    modifier = Modifier.fillMaxWidth().heightIn(min = 48.dp).testTag("ask_history_toggle"),
                    contentPadding = PaddingValues(horizontal = 4.dp),
                ) {
                    Text(if (historyExpanded) "이전 대화 접기" else "이전 대화 펼쳐보기", modifier = Modifier.weight(1f), textAlign = TextAlign.Start)
                    Icon(if (historyExpanded) Icons.Default.KeyboardArrowUp else Icons.Default.KeyboardArrowDown, contentDescription = null)
                }
                if (historyExpanded) {
                    state.history.forEach { item -> HistoryCard(item, product, onProductEvent) }
                }
            }
            if (product != null && (state.status == "succeeded" || state.history.any { it.status == "succeeded" })) AskFeedback(product, onProductEvent)
            Spacer(Modifier.height(4.dp))
        }
        HorizontalDivider(color = CardBorder)
        Row(
            Modifier.fillMaxWidth().background(Color.White).padding(horizontal = 16.dp, vertical = 10.dp),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.spacedBy(8.dp),
        ) {
            val candidateCount = if (state.status == "needs_candidates") {
                state.draft.split(',', '，', '\n').map { it.trim() }.count { it.isNotEmpty() }
            } else 0
            val tooManyCandidates = state.status == "needs_candidates" && candidateCount > 10
            OutlinedTextField(
                value = state.draft,
                onValueChange = { onEvent(AppEvent.DraftChanged(it)) },
                modifier = Modifier.weight(1f).focusRequester(inputFocus).testTag("ask_input"),
                enabled = !state.isBusy,
                placeholder = { Text(if (state.status == "needs_candidates") "후보를 적어 주세요" else "질문이나 바꿀 조건을 적어 주세요") },
                minLines = 1,
                maxLines = 4,
                shape = RoundedCornerShape(18.dp),
                textStyle = MaterialTheme.typography.bodyLarge,
                isError = state.draft.length > 2000 || tooManyCandidates,
                supportingText = when {
                    tooManyCandidates -> { { Text("후보를 10개 이하로 줄여 주세요. (현재 ${candidateCount}개)") } }
                    state.draft.length > 1800 -> { { Text("${state.draft.length} / 2,000자") } }
                    else -> null
                },
                colors = OutlinedTextFieldDefaults.colors(unfocusedBorderColor = CardBorder),
                keyboardOptions = KeyboardOptions(imeAction = ImeAction.Send),
                keyboardActions = KeyboardActions(onSend = { if (!tooManyCandidates) submit() }),
            )
            Button(
                onClick = { submit() },
                enabled = !state.isBusy && state.canSubmit && state.draft.isNotBlank() && state.draft.length <= 2000 && !tooManyCandidates,
                modifier = Modifier.size(52.dp).testTag("ask_submit"),
                shape = RoundedCornerShape(17.dp),
                contentPadding = PaddingValues(0.dp),
            ) { Icon(Icons.AutoMirrored.Filled.Send, contentDescription = "보내기", modifier = Modifier.size(22.dp)) }
        }
    }
    if (confirmNewQuestion) {
        AlertDialog(
            onDismissRequest = { confirmNewQuestion = false },
            title = { Text("새 질문을 시작할까요?") },
            text = { Text("아직 보내지 않은 입력은 지워져요. 저장된 대화는 내 펫에서 다시 볼 수 있어요.") },
            confirmButton = {
                TextButton(onClick = { confirmNewQuestion = false; onEvent(AppEvent.NewQuestion) }) { Text("새 질문 시작") }
            },
            dismissButton = { TextButton(onClick = { confirmNewQuestion = false }) { Text("계속 작성") } },
        )
    }
}

@Composable
private fun EmptyAsk(onEvent: (AppEvent) -> Unit) {
    Column(Modifier.fillMaxWidth().padding(top = 8.dp), horizontalAlignment = Alignment.CenterHorizontally) {
        PetImage(R.drawable.gorumi_thinking, "고민을 듣는 고르미", Modifier.size(142.dp))
        Text("함께 골라볼까요?", style = MaterialTheme.typography.headlineMedium, textAlign = TextAlign.Center)
        Text(
            "먹고 싶은 것, 쉬는 날 하고 싶은 것.\n고민을 편하게 적어 주세요.",
            style = MaterialTheme.typography.bodyLarge,
            color = QuietInk,
            textAlign = TextAlign.Center,
            modifier = Modifier.padding(top = 10.dp, bottom = 22.dp),
        )
        listOf("매운 거 빼고 저녁 추천해 줘", "집에서 혼자 할 여가 추천해 줘").forEachIndexed { index, example ->
            OutlinedButton(
                onClick = { onEvent(AppEvent.DraftChanged(example)) },
                modifier = Modifier.fillMaxWidth().heightIn(min = 48.dp).padding(bottom = 8.dp).testTag("example_$index"),
                border = BorderStroke(1.dp, CardBorder),
                shape = RoundedCornerShape(15.dp),
            ) { Text(example, textAlign = TextAlign.Center) }
        }
        Text("다른 고민은 후보를 알려주면 함께 골라볼게요.", style = MaterialTheme.typography.bodyMedium, color = QuietInk, textAlign = TextAlign.Center)
    }
}

@Composable
private fun WorkingCard(status: String) {
    SoftCard {
        PetImage(R.drawable.gorumi_thinking, null, Modifier.size(104.dp).align(Alignment.CenterHorizontally))
        Text(
            when (status) {
                "submitting" -> "질문을 보내고 있어요"
                "recovering" -> "저장된 답을 확인하고 있어요"
                "queued" -> "차례를 기다리고 있어요"
                else -> "고르미가 고르고 있어요"
            },
            style = MaterialTheme.typography.titleMedium,
        )
        Text("화면을 나가도 접수한 추천은 계속돼요.", style = MaterialTheme.typography.bodyMedium, color = QuietInk)
        LinearProgressIndicator(modifier = Modifier.fillMaxWidth().padding(top = 8.dp), trackColor = CeladonLight)
    }
}

@Composable
private fun RecommendationCard(recommendation: RecommendationUi, previous: Boolean, actions: @Composable ColumnScope.() -> Unit = {}) {
    SoftCard(modifier = Modifier.testTag(if (previous) "previous_recommendation" else "latest_recommendation"), color = if (previous) CeladonLight else Color.White) {
        Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
            SmallLabel(if (previous) "이전 추천" else "고르미가 골랐어요")
            Spacer(Modifier.weight(1f))
            if (!previous) PetImage(R.drawable.gorumi_happy, null, Modifier.size(64.dp))
        }
        Text(recommendation.name, style = if (previous) MaterialTheme.typography.titleLarge else MaterialTheme.typography.headlineLarge)
        if (recommendation.reason.isNotBlank()) Text(recommendation.reason, style = MaterialTheme.typography.bodyLarge, color = QuietInk)
        actions()
    }
}

@Composable
private fun HistoryCard(item: HistoryItemUi, product: ProductUiState?, onProductEvent: (ProductEvent) -> Unit) {
    SoftCard {
        Text(statusText(item.status), style = MaterialTheme.typography.labelLarge, color = QuietInk)
        if (item.prompt.isNotBlank()) Text(item.prompt, style = MaterialTheme.typography.titleMedium)
        if (item.reply.isNotBlank()) Text(item.reply, style = MaterialTheme.typography.bodyLarge)
        else if (item.recommendationName != null) Text(item.recommendationName, style = MaterialTheme.typography.bodyLarge)
        if (product != null && item.status == "succeeded") AskRating(product, item.id, onProductEvent)
    }
}

@Composable
private fun PetScreen(state: AppUiState, onEvent: (AppEvent) -> Unit, product: ProductUiState?, onProductEvent: (ProductEvent) -> Unit) {
    var showAll by rememberSaveable { mutableStateOf(false) }
    val horizontal = Modifier.padding(horizontal = 24.dp)
    LazyColumn(
        modifier = Modifier.fillMaxSize(),
        contentPadding = PaddingValues(bottom = 12.dp),
        verticalArrangement = Arrangement.spacedBy(18.dp),
    ) {
        item {
            ScreenHeader("내 펫", onSettings = { if (product == null) onEvent(AppEvent.OpenSettings) else onProductEvent(ProductEvent.OpenAccount) })
        }
        if (product != null) {
            if (product.loading || product.error != null || product.notice != null) {
                item {
                    Column(horizontal, verticalArrangement = Arrangement.spacedBy(18.dp)) {
                        ProductMessages(product, onProductEvent)
                    }
                }
            }
            product.pet?.let { pet ->
                item {
                    Box(horizontal) {
                        PetGrowthCard(pet, product.loading, onProductEvent)
                    }
                }
                item {
                    OutlinedButton(
                        onClick = { onProductEvent(ProductEvent.OpenTastes) },
                        modifier = horizontal.fillMaxWidth().testTag("open_tastes"),
                    ) { Text("배운 취향 보기") }
                }
            }
            item {
                OutlinedButton(
                    onClick = { onProductEvent(ProductEvent.OpenInitial) },
                    modifier = horizontal.fillMaxWidth().testTag("open_initial"),
                ) { Text("처음 취향 질문") }
            }
            item {
                OutlinedButton(
                    onClick = { onProductEvent(ProductEvent.OpenDailyHistory) },
                    modifier = horizontal.fillMaxWidth().testTag("open_daily_history"),
                ) { Text("오늘의 질문 기록") }
            }
        } else {
            item {
                SoftCard(modifier = horizontal, color = CeladonLight) {
                    Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(18.dp)) {
                        PetImage(R.drawable.gorumi_neutral, "청자빛 고르미", Modifier.size(108.dp))
                        Column(verticalArrangement = Arrangement.spacedBy(6.dp), modifier = Modifier.weight(1f)) {
                            Text("고르미", style = MaterialTheme.typography.titleLarge)
                            Text("작은 선택을 함께하는 친구", style = MaterialTheme.typography.bodyMedium, color = QuietInk)
                        }
                    }
                }
            }
        }
        item {
            Column(horizontal, verticalArrangement = Arrangement.spacedBy(5.dp)) {
                Text("함께 고른 기록", style = MaterialTheme.typography.titleLarge)
                Text(if (product == null) "이 기기에서 시작한 대화예요." else "계정에 저장한 대화를 이어가요.", style = MaterialTheme.typography.bodyMedium, color = QuietInk)
            }
        }
        if (state.conversations.isEmpty()) {
            item {
                SoftCard(modifier = horizontal) {
                    Text("아직 나눈 고민이 없어요", style = MaterialTheme.typography.titleMedium)
                    Text("첫 질문을 남기면 여기서 다시 볼 수 있어요.", style = MaterialTheme.typography.bodyMedium, color = QuietInk)
                    TextButton(onClick = { onEvent(AppEvent.SelectTab(AppTab.ASK)) }) { Text("물어보러 가기") }
                }
            }
        } else {
            val visible = if (showAll) state.conversations else state.conversations.take(3)
            items(visible, key = { it.id }) { conversation ->
                Surface(
                    onClick = { onEvent(AppEvent.OpenConversation(conversation.id)) },
                    shape = RoundedCornerShape(20.dp),
                    color = Color.White,
                    border = BorderStroke(1.dp, CardBorder),
                    modifier = horizontal.fillMaxWidth().testTag("conversation_${conversation.id}"),
                ) {
                    Row(Modifier.padding(18.dp), verticalAlignment = Alignment.CenterVertically) {
                        Column(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(6.dp)) {
                            Text(conversation.title, style = MaterialTheme.typography.titleMedium, maxLines = 2, overflow = TextOverflow.Ellipsis)
                            Text(
                                listOf(statusText(conversation.status), conversation.updatedLabel).filter { it.isNotBlank() }.joinToString(" · "),
                                style = MaterialTheme.typography.bodyMedium,
                                color = QuietInk,
                            )
                        }
                        Icon(Icons.Default.KeyboardArrowRight, contentDescription = "대화 이어보기", tint = QuietInk)
                    }
                }
            }
            if (state.conversations.size > 3) {
                item {
                    TextButton(onClick = { showAll = !showAll }, modifier = horizontal.fillMaxWidth()) {
                        Text(if (showAll) "최근 기록만 보기" else "전체 기록 보기 (${state.conversations.size})")
                    }
                }
            }
        }
        if (product == null) {
            item {
                SoftCard(modifier = horizontal) {
                    Text("앞으로 함께할 이야기", style = MaterialTheme.typography.titleMedium)
                    Text("취향을 기억하고 자라는 모습은 준비 중이에요. 지금은 고민을 함께 고르고 기록할 수 있어요.", style = MaterialTheme.typography.bodyMedium, color = QuietInk)
                }
            }
        }
    }
}

@Composable
internal fun SoftCard(modifier: Modifier = Modifier, color: Color = Color.White, content: @Composable ColumnScope.() -> Unit) {
    Card(
        modifier = modifier.fillMaxWidth(),
        shape = RoundedCornerShape(24.dp),
        colors = CardDefaults.cardColors(containerColor = color),
        border = BorderStroke(1.dp, CardBorder),
    ) {
        Column(Modifier.padding(20.dp), verticalArrangement = Arrangement.spacedBy(12.dp), content = content)
    }
}

@Composable
internal fun SmallLabel(text: String) {
    Text(
        text,
        style = MaterialTheme.typography.labelLarge,
        color = Ink,
        modifier = Modifier.clip(CircleShape).background(CeladonLight).padding(horizontal = 12.dp, vertical = 6.dp),
    )
}

@Composable
internal fun PetImage(resource: Int, description: String?, modifier: Modifier = Modifier) {
    Image(painterResource(resource), contentDescription = description, modifier = modifier, contentScale = ContentScale.Fit)
}

private fun statusText(status: String): String = when (status) {
    "succeeded" -> "추천 완료"
    "needs_candidates" -> "후보 기다리는 중"
    "needs_clarification" -> "답변 기다리는 중"
    "no_candidates" -> "후보·조건 변경 필요"
    "failed" -> "다시 확인 필요"
    "queued", "running", "submitting", "recovering" -> "추천 중"
    else -> "물어보기"
}

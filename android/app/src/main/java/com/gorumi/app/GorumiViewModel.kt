package com.gorumi.app

import android.app.Application
import androidx.credentials.exceptions.GetCredentialCancellationException
import androidx.credentials.exceptions.NoCredentialException
import androidx.lifecycle.AndroidViewModel
import androidx.lifecycle.SavedStateHandle
import androidx.lifecycle.viewModelScope
import com.gorumi.app.ui.*
import com.gorumi.core.*
import com.kakao.sdk.common.model.ClientError
import com.kakao.sdk.common.model.ClientErrorCause
import java.io.File
import java.io.IOException
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Job
import kotlinx.coroutines.NonCancellable
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.async
import kotlinx.coroutines.cancel
import kotlinx.coroutines.coroutineScope
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext

// Connection configuration is development-only; signed-in account credentials live separately.
data class ConnectionUiState(val visible: Boolean = false, val current: ConnectionSettings? = null, val saving: Boolean = false, val error: String? = null)

class GorumiViewModel(application: Application, private val savedState: SavedStateHandle) : AndroidViewModel(application) {
    private val settingsStore = AppSettingsStore(application)
    private val sessionStore = AccountSessionStore(application)
    private val mutableUi = MutableStateFlow(AppUiState())
    val ui = mutableUi.asStateFlow()
    private val mutableProduct = MutableStateFlow(ProductUiState())
    val product = mutableProduct.asStateFlow()
    private val mutableConnection = MutableStateFlow(ConnectionUiState())
    val connection = mutableConnection.asStateFlow()
    private var tab = runCatching { AppTab.valueOf(savedState["tab"] ?: "HOME") }.getOrDefault(AppTab.HOME)
    private var controller: ConversationController? = null
    private var controllerScope: CoroutineScope? = null
    private var collector: Job? = null
    private var foreground = false
    private var settings: ConnectionSettings? = null
    private var session: AuthSession? = null
    private var repository: ProductRepository? = null
    private var draftStore: AccountDraftStore? = null
    private var operation: Job? = null
    private var feedbackJob: Job? = null
    private val draftSaveJobs = mutableMapOf<String, Job>()
    private val pendingDraftWrites = mutableMapOf<String, suspend (AccountDraftStore) -> Unit>()
    private var generation = 0
    private var lastJobKey: String? = null
    private var serverConversations: List<ServerConversation>? = null

    init {
        val initial = runCatching {
            settingsStore.load() ?: BuildConfig.API_URL.takeIf(String::isNotBlank)?.let {
                ConnectionSettings(validateBaseUrl(it, BuildConfig.DEBUG), "")
            }
        }
        val value = initial.getOrNull()
        if (value != null) configure(value)
        else {
            mutableProduct.value = ProductUiState(route = ProductRoute.LOGIN, error = if (initial.isFailure) "연결 설정을 읽지 못했어요. 다시 입력해 주세요." else "먼저 서버를 연결해 주세요.")
            mutableConnection.value = ConnectionUiState(visible = BuildConfig.DEBUG)
        }
    }

    fun onEvent(event: AppEvent) {
        when (event) {
            is AppEvent.SelectTab -> { selectTab(event.tab); if (session != null) refreshInBackground() }
            is AppEvent.DraftChanged -> controller?.updateDraft(event.text)
            is AppEvent.OpenConversation -> {
                controller?.pause()
                tab = AppTab.ASK; savedState["tab"] = tab.name
                mutableProduct.value = mutableProduct.value.copy(route = ProductRoute.MAIN)
                render(); controller?.openConversation(event.id); updateVisibility()
            }
            AppEvent.Submit -> controller?.submit()
            AppEvent.Another -> controller?.another()
            AppEvent.Skip -> controller?.skipClarification()
            AppEvent.Retry -> controller?.retry()
            AppEvent.NewQuestion -> controller?.newConversation()
            AppEvent.OpenSettings -> showSettings()
        }
    }

    fun onProductEvent(event: ProductEvent) {
        when (event) {
            is ProductEvent.OAuth -> Unit // Activity owns the provider UI and cancellation lifetime.
            ProductEvent.Logout -> runOperation { logoutInternal() }
            is ProductEvent.DevLogin -> runOperation {
                require(BuildConfig.DEBUG && mutableProduct.value.developmentEnabled)
                val configured = requireNotNull(settings)
                val result = RetrofitProductRepository.create(configured.baseUrl, configured.token).developmentLogin(event.profile)
                activate(result)
            }
            ProductEvent.Refresh -> runOperation { refreshCurrent() }
            ProductEvent.Back -> {
                mutableProduct.value = mutableProduct.value.copy(route = when (mutableProduct.value.route) {
                    ProductRoute.DAILY_DETAIL -> ProductRoute.DAILY_LIST
                    ProductRoute.DAILY_HISTORY -> ProductRoute.DAILY_LIST
                    else -> if (session == null) ProductRoute.LOGIN else ProductRoute.MAIN
                }, error = null, notice = null)
                updateVisibility()
            }
            ProductEvent.OpenDailyList -> runOperation {
                mutableProduct.value = mutableProduct.value.copy(route = ProductRoute.DAILY_LIST, dailyDetail = null)
                updateVisibility(); refreshDailyAndProfile()
            }
            is ProductEvent.OpenDaily -> runOperation { openDaily(event.id) }
            ProductEvent.OpenDailyHistory -> runOperation {
                mutableProduct.value = mutableProduct.value.copy(route = ProductRoute.DAILY_HISTORY)
                updateVisibility()
                val history = api().dailyHistory()
                mutableProduct.value = mutableProduct.value.copy(dailyHistory = history.questions.map(DailySummary::toUi))
            }
            ProductEvent.OpenInitial -> runOperation {
                mutableProduct.value = mutableProduct.value.copy(route = ProductRoute.INITIAL_QUESTIONS)
                updateVisibility(); refreshProfile()
            }
            ProductEvent.OpenTastes -> runOperation {
                mutableProduct.value = mutableProduct.value.copy(
                    route = ProductRoute.TASTES,
                    notice = null,
                    tastesLoaded = false,
                    learnedTastes = emptyList(),
                    correctedTastes = emptyList(),
                )
                updateVisibility()
                mutableProduct.value = api().learnedTastes().applyTo(mutableProduct.value)
            }
            ProductEvent.OpenAccount -> {
                mutableProduct.value = mutableProduct.value.copy(route = ProductRoute.ACCOUNT, error = null, notice = null)
                updateVisibility()
            }
            is ProductEvent.OnboardingDraftChanged -> {
                mutableProduct.value = mutableProduct.value.copy(onboarding = event.value)
                saveDraft("onboarding") { it.saveOnboarding(event.value) }
            }
            is ProductEvent.CreatePet -> runOperation {
                val result = api().createPet(CreatePet(event.name.trim(), event.temperament, event.answers, event.ageConfirmed, event.sharedTrainingConsent))
                mutableProduct.value = result.applyTo(mutableProduct.value).copy(route = ProductRoute.MAIN)
                cancelDraftSave("onboarding")
                draftStore?.saveOnboarding(OnboardingUi())
                connectConversation(); refreshSummary(includeProfile = false); updateVisibility()
            }
            is ProductEvent.RenamePet -> runOperation { mutableProduct.value = api().renamePet(event.name.trim()).applyTo(mutableProduct.value) }
            is ProductEvent.InitialAnswer -> runOperation { mutableProduct.value = api().initialAnswer(event.id, event.optionId).applyTo(mutableProduct.value) }
            is ProductEvent.CorrectTaste -> runOperation {
                mutableProduct.value = api().correctTaste(event.key, event.label).applyTo(mutableProduct.value)
            }
            is ProductEvent.RestoreTaste -> runOperation {
                mutableProduct.value = api().restoreTaste(event.key).applyTo(mutableProduct.value)
            }
            is ProductEvent.UpdateConsent -> runOperation {
                mutableProduct.value = api().updateConsent(event.sharedTrainingConsent).applyTo(mutableProduct.value)
            }
            is ProductEvent.DailyDraftChanged -> {
                mutableProduct.value = mutableProduct.value.copy(dailyAnswerDraft = event.text)
                mutableProduct.value.dailyDetail?.id?.let { id -> saveDraft("daily:$id") { it.saveDraft("daily", id, event.text) } }
            }
            is ProductEvent.SaveDailyReaction -> runOperation {
                val id = requireNotNull(mutableProduct.value.dailyDetail?.id)
                val next = api().reactDaily(id, DailyReaction(event.kind, event.value, event.confirmLate))
                mutableProduct.value = mutableProduct.value.copy(dailyDetail = next.toUi(), serverDate = next.serverDate)
                if (event.kind == "answer" && mutableProduct.value.dailyAnswerDraft == event.value.orEmpty()) {
                    mutableProduct.value = mutableProduct.value.copy(dailyAnswerDraft = next.answer.orEmpty())
                    cancelDraftSave("daily:$id")
                    draftStore?.saveDraft("daily", id, next.answer.orEmpty())
                }
                refreshDailyAndProfile()
            }
            is ProductEvent.ToggleDailyLearning -> runOperation {
                val id = requireNotNull(mutableProduct.value.dailyDetail?.id)
                mutableProduct.value = mutableProduct.value.copy(dailyDetail = api().dailyLearning(id, event.included).toUi())
                refreshDailyAndProfile()
            }
            ProductEvent.DeleteDaily -> runOperation {
                val id = requireNotNull(mutableProduct.value.dailyDetail?.id)
                api().deleteDaily(id)
                cancelDraftSave("daily:$id")
                draftStore?.saveDraft("daily", id, "")
                mutableProduct.value = mutableProduct.value.copy(dailyDetail = null, route = ProductRoute.DAILY_LIST)
                refreshDailyAndProfile()
            }
            is ProductEvent.RateRecommendation -> runOperation {
                val id = requireNotNull(controller?.state?.value?.conversationId)
                mutableProduct.value = api().rate(id, event.jobId, event.value).applyTo(mutableProduct.value)
                refreshProfile()
            }
            is ProductEvent.ActualChoiceDraftChanged -> {
                mutableProduct.value = mutableProduct.value.copy(actualChoiceDraft = event.text)
                controller?.state?.value?.conversationId?.let { id -> saveDraft("actual:$id") { it.saveDraft("actual", id, event.text) } }
            }
            is ProductEvent.ActualChoice -> runOperation {
                val id = requireNotNull(controller?.state?.value?.conversationId)
                val next = api().actualChoice(id, event.value)
                mutableProduct.value = next.applyTo(mutableProduct.value)
                if (mutableProduct.value.actualChoiceDraft == event.value.orEmpty()) {
                    mutableProduct.value = mutableProduct.value.copy(actualChoiceDraft = next.actualChoice.orEmpty())
                    cancelDraftSave("actual:$id")
                    draftStore?.saveDraft("actual", id, next.actualChoice.orEmpty())
                }
                refreshProfile()
            }
            is ProductEvent.ToggleConversationLearning -> runOperation {
                val id = requireNotNull(controller?.state?.value?.conversationId)
                mutableProduct.value = api().conversationLearning(id, event.included).applyTo(mutableProduct.value)
                refreshProfile()
            }
            ProductEvent.DeleteConversation -> runOperation {
                val id = requireNotNull(controller?.state?.value?.conversationId)
                api().deleteConversation(id)
                controller?.forgetConversation(id)
                serverConversations = serverConversations?.filterNot { it.id == id }
                cancelDraftSave("actual:$id")
                draftStore?.saveDraft("actual", id, "")
                mutableProduct.value = mutableProduct.value.copy(
                    currentConversationId = null,
                    currentRequestId = null,
                    feedbackLoaded = false,
                    actualChoiceDraft = "",
                )
                render()
                refreshProfile(); refreshRecords()
            }
        }
    }

    suspend fun oauth(
        event: ProductEvent.OAuth,
        tokenProvider: suspend (String?) -> String,
        onDeleted: (suspend () -> Unit)? = null,
    ) {
        if (mutableProduct.value.loading) return
        val ticket = generation
        mutableProduct.value = mutableProduct.value.copy(loading = true, error = null, notice = null)
        try {
            val configured = requireNotNull(settings)
            val publicApi = RetrofitProductRepository.create(configured.baseUrl)
            val challenge = if (event.provider == "google") publicApi.challenge() else null
            val providerToken = tokenProvider(challenge?.nonce)
            if (ticket != generation) return
            val proof = AuthProof(event.provider, providerToken, challenge?.challengeId, confirm = event.action == "delete")
            when (event.action) {
                "login" -> activate(publicApi.exchange(proof))
                "link" -> updateSession(api().link(proof))
                "unlink" -> updateSession(api().unlink(requireNotNull(event.targetProvider), proof))
                "delete" -> {
                    api().deleteAccount(proof)
                    withContext(NonCancellable) {
                        val account = session
                        cancelAllDraftSaves()
                        draftStore?.clear()
                        if (account != null) File(getApplication<Application>().noBackupFilesDir, "session-${accountNamespace(configured.baseUrl, account.userId)}.json").delete()
                        clearProviderCredentials(onDeleted)
                        if (ticket == generation) signOutLocal()
                    }
                }
                else -> error("Unsupported authentication action")
            }
        } catch (cancelled: CancellationException) {
            throw cancelled
        } catch (error: Exception) {
            if (ticket == generation) {
                if (isUserCancelledOAuth(error)) {
                    mutableProduct.value = mutableProduct.value.copy(notice = "인증 확인이 취소됐어요.")
                } else {
                    showError(error, oauthAction = event.action)
                }
            }
        } finally {
            if (ticket == generation) mutableProduct.value = mutableProduct.value.copy(loading = false)
        }
    }

    suspend fun logout(onCleared: (suspend () -> Unit)? = null) {
        if (mutableProduct.value.loading) return
        val ticket = generation
        mutableProduct.value = mutableProduct.value.copy(loading = true, error = null, notice = null)
        try {
            logoutInternal(onCleared, ticket)
        } catch (cancelled: CancellationException) {
            throw cancelled
        } catch (error: Exception) {
            if (ticket == generation) showError(error)
        } finally {
            if (ticket == generation) mutableProduct.value = mutableProduct.value.copy(loading = false)
        }
    }

    private fun selectTab(value: AppTab) {
        tab = value; savedState["tab"] = value.name
        mutableProduct.value = mutableProduct.value.copy(route = if (session == null) ProductRoute.LOGIN else ProductRoute.MAIN)
        render(); updateVisibility()
    }
    fun onForeground(value: Boolean) {
        val resumed = value && !foreground
        val backgrounded = !value && foreground
        foreground = value; updateVisibility()
        if (backgrounded) flushAllDraftSaves()
        if (resumed && session != null && mutableProduct.value.pet != null) refreshInBackground()
    }
    private fun updateVisibility() {
        if (foreground && tab == AppTab.ASK && mutableProduct.value.route == ProductRoute.MAIN && !mutableConnection.value.visible) controller?.resume()
        else controller?.pause()
    }
    fun showSettings() {
        if (!BuildConfig.DEBUG) return
        mutableConnection.value = mutableConnection.value.copy(visible = true, error = null)
        updateVisibility()
    }
    fun dismissSettings() {
        if (mutableConnection.value.saving) return
        mutableConnection.value = mutableConnection.value.copy(visible = false); updateVisibility()
    }
    fun saveConnection(url: String, token: String) {
        if (!BuildConfig.DEBUG || mutableConnection.value.saving) return
        val next = try { validateConnection(url, token, true) } catch (error: IllegalArgumentException) {
            mutableConnection.value = mutableConnection.value.copy(error = error.message); return
        }
        mutableConnection.value = mutableConnection.value.copy(saving = true, error = null)
        viewModelScope.launch {
            try { settingsStore.save(next); configure(next) }
            catch (cancelled: CancellationException) { throw cancelled }
            catch (_: Exception) { mutableConnection.value = mutableConnection.value.copy(saving = false, error = "연결 설정을 저장하지 못했어요.") }
        }
    }

    private fun configure(value: ConnectionSettings) {
        generation++; operation?.cancel(); disconnectConversation(); session = null
        settings = value; repository = RetrofitProductRepository.create(value.baseUrl)
        serverConversations = null; draftStore = null
        mutableProduct.value = ProductUiState(route = ProductRoute.STARTING)
        mutableConnection.value = ConnectionUiState(current = value)
        runOperation {
            loadAuthConfig()
            val stored = sessionStore.load(value.baseUrl)
            if (stored != null) {
                try {
                    val current = RetrofitProductRepository.create(value.baseUrl, stored.accessToken).session()
                    require(current.userId == stored.userId)
                    activate(stored.copy(expiresAt = current.expiresAt, providers = current.providers))
                } catch (error: ApiException) {
                    if (error.statusCode != 401) throw error
                    sessionStore.clear(); mutableProduct.value = mutableProduct.value.copy(route = ProductRoute.LOGIN)
                }
            } else mutableProduct.value = mutableProduct.value.copy(route = ProductRoute.LOGIN)
        }
    }
    private suspend fun loadAuthConfig() {
        val configured = requireNotNull(settings)
        val config = RetrofitProductRepository.create(configured.baseUrl).authConfig()
        mutableProduct.value = mutableProduct.value.copy(
            googleEnabled = config.googleEnabled && BuildConfig.GOOGLE_WEB_CLIENT_ID.isNotBlank(),
            kakaoEnabled = config.kakaoEnabled && BuildConfig.KAKAO_NATIVE_APP_KEY.isNotBlank(),
            developmentEnabled = BuildConfig.DEBUG && config.developmentEnabled && configured.token.isNotBlank(),
        )
    }
    private suspend fun activate(value: AuthSession) {
        val configured = requireNotNull(settings)
        require(value.accessToken.isNotBlank())
        sessionStore.save(configured.baseUrl, value)
        disconnectConversation(); session = value; serverConversations = null
        repository = RetrofitProductRepository.create(configured.baseUrl, value.accessToken)
        val drafts = AccountDraftStore(File(getApplication<Application>().noBackupFilesDir, "drafts-${accountNamespace(configured.baseUrl, value.userId)}.json"))
        draftStore = drafts
        val onboarding = drafts.load()
        mutableProduct.value = mutableProduct.value.copy(userId = value.userId, providers = value.providers, onboarding = onboarding, error = null, notice = null)
        val profile = api().profile()
        mutableProduct.value = profile.applyTo(mutableProduct.value).copy(route = if (profile.pet == null) ProductRoute.ONBOARDING else ProductRoute.MAIN)
        if (profile.pet != null) { connectConversation(); refreshSummary(includeProfile = false) }
        updateVisibility()
    }
    private suspend fun updateSession(value: AuthSession) {
        val current = requireNotNull(session)
        require(value.userId == current.userId)
        session = current.copy(providers = value.providers, expiresAt = value.expiresAt)
        sessionStore.save(requireNotNull(settings).baseUrl, requireNotNull(session))
        mutableProduct.value = mutableProduct.value.copy(providers = value.providers)
    }
    private fun connectConversation() {
        disconnectConversation()
        val configured = requireNotNull(settings); val account = requireNotNull(session)
        val scope = CoroutineScope(viewModelScope.coroutineContext + SupervisorJob(viewModelScope.coroutineContext[Job]))
        controllerScope = scope
        val file = File(getApplication<Application>().noBackupFilesDir, "session-${accountNamespace(configured.baseUrl, account.userId)}.json")
        val next = ConversationController(RetrofitRecommendationRepository.create(configured.baseUrl, account.accessToken), AndroidSessionStore(file), scope)
        controller = next; lastJobKey = null
        collector = scope.launch {
            next.state.collect { state ->
                render()
                if (state.error?.code == "unauthorized") { expireSession(); return@collect }
                val key = "${state.conversationId}:${state.latestJob?.requestId}:${state.latestJob?.status}"
                if (key != lastJobKey) {
                    lastJobKey = key
                    val changedConversation = mutableProduct.value.currentConversationId != state.conversationId
                    mutableProduct.value = mutableProduct.value.copy(currentConversationId = state.conversationId, currentRequestId = state.latestJob?.requestId,
                        feedbackLoaded = if (changedConversation) false else mutableProduct.value.feedbackLoaded,
                        actualChoiceDraft = if (changedConversation) "" else mutableProduct.value.actualChoiceDraft)
                    state.conversationId?.let { loadFeedback(it, changedConversation) }
                    if (state.latestJob?.status == JobStatus.SUCCEEDED) refreshInBackground()
                }
            }
        }
        render(); updateVisibility()
    }
    private fun disconnectConversation() {
        cancelAllDraftSaves()
        controller?.pause(); collector?.cancel(); controllerScope?.cancel(); feedbackJob?.cancel()
        controller = null; collector = null; controllerScope = null
        mutableUi.value = AppUiState(tab = tab, canSubmit = false)
    }
    private fun loadFeedback(id: String, loadDraft: Boolean) {
        feedbackJob?.cancel()
        val ticket = generation; val currentApi = repository ?: return; val drafts = draftStore
        feedbackJob = viewModelScope.launch {
            try {
                val response = currentApi.feedback(id)
                val draft = if (loadDraft) {
                    flushDraftSave("actual:$id")
                    drafts?.readDraft("actual", id)
                } else null
                if (ticket == generation && controller?.state?.value?.conversationId == id) {
                    mutableProduct.value = response.applyTo(mutableProduct.value).let { if (loadDraft) it.copy(actualChoiceDraft = draft?.ifEmpty { response.actualChoice.orEmpty() } ?: response.actualChoice.orEmpty()) else it }
                }
            } catch (cancelled: CancellationException) { throw cancelled }
            catch (error: Exception) { if (ticket == generation) showError(error) }
        }
    }
    private fun render() {
        val current = controller?.state?.value
        val base = current?.toAppUiState(tab) ?: AppUiState(tab = tab, canSubmit = false)
        val records = serverConversations
        mutableUi.value = if (records == null) base else base.copy(conversations = records.map { ConversationSummaryUi(it.id, it.title, it.status) })
    }
    private suspend fun refreshProfile() { mutableProduct.value = api().profile().applyTo(mutableProduct.value) }
    private suspend fun refreshRecords() { serverConversations = api().conversations().conversations; render() }
    private suspend fun refreshDailyAndProfile() = coroutineScope {
        val daily = async { api().dailyQuestions() }
        val profile = async { api().profile() }
        val dailyResult = daily.await()
        val profileResult = profile.await()
        mutableProduct.value = profileResult.applyTo(dailyResult.applyTo(mutableProduct.value))
    }
    private suspend fun refreshSummary(includeProfile: Boolean = true) = coroutineScope {
        val profile = if (includeProfile) async { api().profile() } else null
        val daily = async { api().dailyQuestions() }
        val conversations = async { api().conversations() }
        val profileResult = profile?.await()
        val dailyResult = daily.await()
        val conversationsResult = conversations.await()
        mutableProduct.value = dailyResult.applyTo(
            profileResult?.applyTo(mutableProduct.value) ?: mutableProduct.value,
        )
        serverConversations = conversationsResult.conversations
        render()
    }
    private suspend fun openDaily(id: String) {
        mutableProduct.value = mutableProduct.value.copy(route = ProductRoute.DAILY_DETAIL, dailyDetail = null, dailyAnswerDraft = "")
        updateVisibility()
        val detail = api().openDaily(id)
        flushDraftSave("daily:$id")
        val draft = draftStore?.readDraft("daily", id).orEmpty()
        mutableProduct.value = mutableProduct.value.copy(dailyDetail = detail.toUi(), serverDate = detail.serverDate, dailyAnswerDraft = draft.ifEmpty { detail.answer.orEmpty() })
    }
    private suspend fun refreshCurrent() {
        if (session == null) {
            val configured = settings ?: run { showSettings(); return }
            configure(configured); return
        }
        refreshProfile()
        if (mutableProduct.value.pet == null) { mutableProduct.value = mutableProduct.value.copy(route = ProductRoute.ONBOARDING); return }
        coroutineScope {
            val routeRefresh = async {
                when (mutableProduct.value.route) {
                    ProductRoute.DAILY_DETAIL -> mutableProduct.value.dailyDetail?.id?.let { id ->
                        val detail = api().openDaily(id)
                        mutableProduct.value = mutableProduct.value.copy(dailyDetail = detail.toUi(), serverDate = detail.serverDate)
                    }
                    ProductRoute.DAILY_HISTORY -> mutableProduct.value = mutableProduct.value.copy(dailyHistory = api().dailyHistory().questions.map(DailySummary::toUi))
                    ProductRoute.TASTES -> mutableProduct.value = api().learnedTastes().applyTo(mutableProduct.value)
                    else -> Unit
                }
            }
            val summaryRefresh = async { refreshSummary(includeProfile = false) }
            routeRefresh.await()
            summaryRefresh.await()
        }
    }
    private fun refreshInBackground() {
        if (mutableProduct.value.loading || session == null || mutableProduct.value.pet == null) return
        runOperation { refreshSummary() }
    }
    private fun runOperation(block: suspend () -> Unit) {
        if (mutableProduct.value.loading) return
        val ticket = generation
        mutableProduct.value = mutableProduct.value.copy(loading = true, error = null, notice = null)
        operation = viewModelScope.launch {
            try { block() }
            catch (cancelled: CancellationException) { throw cancelled }
            catch (error: Exception) { if (ticket == generation) showError(error) }
            finally { if (ticket == generation) mutableProduct.value = mutableProduct.value.copy(loading = false) }
        }
    }
    private fun saveDraft(key: String, delayMs: Long = 300L, block: suspend (AccountDraftStore) -> Unit) {
        val store = draftStore ?: return
        val ticket = generation
        draftSaveJobs.remove(key)?.cancel()
        pendingDraftWrites[key] = block
        draftSaveJobs[key] = viewModelScope.launch {
            val currentJob = coroutineContext[Job]
            try {
                delay(delayMs)
                if (pendingDraftWrites[key] === block) pendingDraftWrites.remove(key)
                block(store)
            } catch (cancelled: CancellationException) {
                throw cancelled
            } catch (_: Exception) {
                if (ticket == generation) mutableProduct.value = mutableProduct.value.copy(error = "입력을 기기에 저장하지 못했어요. 저장 공간을 확인해 주세요.")
            } finally {
                if (draftSaveJobs[key] === currentJob) draftSaveJobs.remove(key)
            }
        }
    }
    private suspend fun flushDraftSave(key: String) {
        draftSaveJobs.remove(key)?.cancel()
        val pending = pendingDraftWrites.remove(key) ?: return
        val store = draftStore ?: return
        val ticket = generation
        try {
            pending(store)
        } catch (cancelled: CancellationException) {
            throw cancelled
        } catch (_: Exception) {
            if (ticket == generation) mutableProduct.value = mutableProduct.value.copy(error = "입력을 기기에 저장하지 못했어요. 저장 공간을 확인해 주세요.")
        }
    }
    private fun flushAllDraftSaves() {
        val writes = pendingDraftWrites.values.toList()
        pendingDraftWrites.clear()
        draftSaveJobs.values.forEach { it.cancel() }
        draftSaveJobs.clear()
        if (writes.isEmpty() || draftStore == null) return
        val store = draftStore ?: return
        val ticket = generation
        viewModelScope.launch {
            withContext(NonCancellable) {
                writes.forEach { write ->
                    try {
                        write(store)
                    } catch (cancelled: CancellationException) {
                        throw cancelled
                    } catch (_: Exception) {
                        if (ticket == generation) mutableProduct.value = mutableProduct.value.copy(error = "입력을 기기에 저장하지 못했어요. 저장 공간을 확인해 주세요.")
                    }
                }
            }
        }
    }
    private fun cancelDraftSave(key: String) {
        draftSaveJobs.remove(key)?.cancel()
        pendingDraftWrites.remove(key)
    }
    private fun cancelAllDraftSaves() {
        draftSaveJobs.values.forEach { it.cancel() }
        draftSaveJobs.clear()
        pendingDraftWrites.clear()
    }
    private fun api() = requireNotNull(repository)
    private fun showError(error: Exception, oauthAction: String? = null) {
        if (error is ApiException && error.statusCode == 401 && session != null && oauthAction == null) {
            expireSession()
            return
        }
        val message = mapProductErrorMessage(error, oauthAction)
        mutableProduct.value = mutableProduct.value.copy(error = message, route = if (mutableProduct.value.route == ProductRoute.STARTING) ProductRoute.LOGIN else mutableProduct.value.route)
    }
    private fun expireSession() {
        disconnectConversation(); session = null
        repository = settings?.let { RetrofitProductRepository.create(it.baseUrl) }
        mutableProduct.value = ProductUiState(route = ProductRoute.LOGIN, googleEnabled = mutableProduct.value.googleEnabled, kakaoEnabled = mutableProduct.value.kakaoEnabled,
            developmentEnabled = mutableProduct.value.developmentEnabled, error = "로그인이 만료됐어요. 다시 로그인하면 이전 대화를 이어갈 수 있어요.")
        viewModelScope.launch { sessionStore.clear() }
    }
    private suspend fun logoutInternal(
        onCleared: (suspend () -> Unit)? = null,
        ticket: Int = generation,
    ) {
        api().logout()
        withContext(NonCancellable) {
            clearProviderCredentials(onCleared)
            if (ticket == generation) signOutLocal()
        }
    }

    private suspend fun clearProviderCredentials(clear: (suspend () -> Unit)?) {
        if (clear == null) return
        try {
            clear()
        } catch (cancelled: CancellationException) {
            throw cancelled
        } catch (_: Exception) {
            // Server logout/deletion already succeeded; local credential cleanup is best-effort.
        }
    }

    private fun isUserCancelledOAuth(error: Exception): Boolean =
        error is GetCredentialCancellationException ||
            (error is ClientError && error.reason == ClientErrorCause.Cancelled)
    private suspend fun signOutLocal() {
        cancelAllDraftSaves(); sessionStore.clear(); disconnectConversation(); session = null; serverConversations = null; draftStore = null
        repository = settings?.let { RetrofitProductRepository.create(it.baseUrl) }
        mutableProduct.value = ProductUiState(route = ProductRoute.LOGIN, googleEnabled = mutableProduct.value.googleEnabled, kakaoEnabled = mutableProduct.value.kakaoEnabled, developmentEnabled = mutableProduct.value.developmentEnabled)
    }
}

internal fun mapProductErrorMessage(error: Exception, oauthAction: String? = null): String = when (error) {
    is NoCredentialException -> "이 기기에 사용할 수 있는 Google 계정이 없어요. 기기 설정에서 Google 계정을 먼저 추가해 주세요."
    is IOException -> "서버에 연결하지 못했어요. 네트워크 연결을 확인한 뒤 다시 시도해 주세요."
    is ApiException -> when (error.statusCode) {
        401 -> if (oauthAction == "unlink" || oauthAction == "delete") {
            "본인 확인에 실패했어요. 현재 계정에 연결된 수단으로 다시 인증해 주세요."
        } else {
            "로그인을 확인하지 못했어요. 다시 로그인해 주세요."
        }
        404 -> "이 기록을 찾을 수 없어요. 목록을 새로 불러와 주세요."
        409 -> when (oauthAction) {
            "link" -> "이미 다른 계정에 연결된 로그인 수단이거나 같은 수단이 이미 연결되어 있어요."
            "unlink" -> "로그인 수단은 한 가지 이상 남겨야 해요. 남은 수단으로 다시 인증해 주세요."
            "login" -> "로그인 정보가 동시에 변경됐어요. 다시 로그인해 주세요."
            else -> "이미 처리됐거나 지금 변경할 수 없어요. 새로고침 후 상태를 확인해 주세요."
        }
        422, 400 -> "입력 내용과 편집 가능 날짜를 확인해 주세요."
        429 -> "요청이 너무 많아요. 잠시 후 다시 시도해 주세요."
        503 -> "서버나 로그인 연결이 아직 준비되지 않았어요. 잠시 뒤 다시 시도해 주세요."
        else -> "처리 결과를 확인하지 못했어요. 입력은 유지되니 다시 시도해 주세요."
    }
    else -> "처리 결과를 확인하지 못했어요. 입력은 유지되니 다시 시도해 주세요."
}

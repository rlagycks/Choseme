package com.gorumi.core

import java.io.IOException
import java.util.UUID
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.CoroutineStart
import kotlinx.coroutines.Job
import kotlinx.coroutines.NonCancellable
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.launch
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.coroutines.withContext
import kotlinx.serialization.SerializationException
import kotlinx.serialization.json.jsonPrimitive

/** One UI-owned controller per connection/profile. Calls are made on the UI dispatcher. */
class ConversationController(
    private val repository: RecommendationRepository,
    private val store: SessionStore,
    private val scope: CoroutineScope,
    private val pollIntervalMillis: Long = 750,
    private val maxPollAttempts: Int = 60,
    private val pollBackoffMillis: List<Long> = listOf(200L, 300L, 500L, pollIntervalMillis),
    private val draftDebounceMillis: Long = 300L,
) {
    private val mutableState = MutableStateFlow(ConversationUiState())
    val state: StateFlow<ConversationUiState> = mutableState.asStateFlow()
    private var snapshot = SessionSnapshot()
    private var draftText = ""
    private var draftRevision = 0L
    private var draftSaveJob: Job? = null
    private var draftDirty = false
    private val persistence = Mutex()
    private var initialized = false
    private var visible = false
    private var restoring: Job? = null
    private var operation: Job? = null
    private var generation = 0

    init { initialize() }

    private fun initialize() {
        if (restoring?.isActive == true || initialized) return
        mutableState.value = mutableState.value.copy(isRestoring = true, error = null)
        restoring = scope.launch {
            try {
                persistence.withLock { snapshot = store.load() }
                draftText = snapshot.draft
                initialized = true
                render(isRestoring = false)
                if (visible) recoverIfNeeded()
            } catch (cancelled: CancellationException) {
                throw cancelled
            } catch (_: Exception) {
                mutableState.value = mutableState.value.copy(
                    isRestoring = false,
                    error = UserFacingError("저장된 대화를 불러오지 못했어요. 다시 시도해 주세요.", code = "storage"),
                )
            }
        }
    }

    fun updateDraft(value: String) {
        if (!initialized) return
        draftText = value
        draftRevision += 1
        draftDirty = true
        // An unresolved outbox still needs its retry action even while a new draft is typed.
        val retainedError = state.value.error.takeIf { snapshot.pending != null }
        mutableState.value = mutableState.value.copy(draft = value, error = retainedError)
        draftSaveJob?.cancel()
        draftSaveJob = scope.launch {
            val currentJob = coroutineContext[Job]
            try {
                if (draftDebounceMillis > 0) delay(draftDebounceMillis)
                withContext(NonCancellable) {
                    if (!draftDirty) return@withContext
                    draftDirty = false
                    // Read the newest text only once this writer owns the persistence lock.
                    persist { it.copy(draft = draftText) }
                    // A network failure may have arrived while the disk write was suspended.
                    render()
                }
            } catch (cancelled: CancellationException) {
                throw cancelled
            } catch (_: Exception) {
                draftDirty = true
                showStorageError()
            } finally {
                if (draftSaveJob === currentJob) draftSaveJob = null
            }
        }
    }

    fun submit(candidates: List<String>? = null) {
        if (!canStart()) return
        val submittedText = draftText.trim()
        val submittedRevision = draftRevision
        launchOperation {
            val pending = snapshot.pending
            if (pending != null) {
                mutableState.value = mutableState.value.copy(error = UserFacingError("이전 요청의 결과를 먼저 확인해 주세요."))
                return@launchOperation
            }
            val text = submittedText
            val choices = candidates?.map(String::trim)
            val validationChoices = choices ?: plainCandidateReply(text)
            val validation = validate(text, validationChoices, snapshot.currentConversationId == null)
            if (validation != null) {
                mutableState.value = mutableState.value.copy(error = UserFacingError(validation, false, "validation"))
                return@launchOperation
            }
            val request = PendingRequest(
                snapshot.currentConversationId,
                RequestPayload(UUID.randomUUID().toString(), message = text.ifBlank { null }, candidates = choices),
                currentRecord()?.title ?: text,
            )
            enqueue(request, submittedRevision)
        }
    }

    fun another() {
        if (!canStart() || state.value.latestJob?.status != JobStatus.SUCCEEDED) return
        launchOperation {
            val id = snapshot.currentConversationId ?: return@launchOperation
            enqueue(PendingRequest(id, RequestPayload(UUID.randomUUID().toString(), action = "another"), currentRecord()?.title.orEmpty()))
        }
    }

    fun skipClarification() {
        if (!canStart() || state.value.latestJob?.status !in setOf(JobStatus.NEEDS_CANDIDATES, JobStatus.NEEDS_CLARIFICATION)) return
        launchOperation {
            val id = snapshot.currentConversationId ?: return@launchOperation
            enqueue(PendingRequest(id, RequestPayload(UUID.randomUUID().toString(), skipClarification = true), currentRecord()?.title.orEmpty()))
        }
    }

    fun retry() {
        if (!initialized) {
            initialize()
            return
        }
        if (!canStart()) return
        launchOperation {
            val pending = snapshot.pending
            when {
                pending != null -> recover(pending)
                state.value.latestJob?.status == JobStatus.FAILED -> {
                    val previous = currentRecord()?.turns?.lastOrNull()?.request
                        ?: snapshot.lastRequest?.takeIf { it.payload.requestId == state.value.latestJob?.requestId }
                    if (previous == null) {
                        render(error = UserFacingError("이 요청의 입력을 기기에서 찾을 수 없어요. 질문을 다시 입력해 주세요.", false, "missing_input"))
                        return@launchOperation
                    }
                    enqueue(previous.copy(
                        conversationId = snapshot.currentConversationId,
                        payload = previous.payload.copy(requestId = UUID.randomUUID().toString()),
                    ))
                }
                snapshot.currentConversationId != null -> refresh(snapshot.currentConversationId!!)
                else -> render(error = null)
            }
        }
    }

    fun newConversation() {
        if (!canStart()) return
        if (snapshot.pending != null) {
            mutableState.value = mutableState.value.copy(error = UserFacingError("이전 요청의 결과를 먼저 확인해 주세요."))
            return
        }
        val revision = draftRevision
        cancelPendingDraftSave()
        launchOperation {
            persist { it.copy(currentConversationId = null, draft = "", lastRequest = null) }
            clearDraftIfUnchanged(revision)
            render(error = null)
        }
    }

    fun openConversation(id: String) {
        if (!canStart()) return
        if (snapshot.pending != null && snapshot.currentConversationId != id) {
            mutableState.value = mutableState.value.copy(error = UserFacingError("진행 중인 요청의 결과를 먼저 확인해 주세요."))
            return
        }
        val revision = draftRevision
        cancelPendingDraftSave()
        launchOperation {
            persist { it.copy(currentConversationId = id, draft = "", lastRequest = null) }
            clearDraftIfUnchanged(revision)
            render(error = null)
            val pending = snapshot.pending
            if (pending != null) recover(pending) else refresh(id)
        }
    }

    suspend fun forgetConversation(id: String) {
        if (!initialized) {
            try {
                persistence.withLock {
                    if (!initialized) snapshot = store.load()
                }
            } catch (cancelled: CancellationException) {
                throw cancelled
            } catch (_: Exception) {
                showStorageError()
                return
            }
        }
        val wasCurrent = snapshot.currentConversationId == id
        val cancelsOperation = wasCurrent || snapshot.pending?.conversationId == id
        if (cancelsOperation) {
            generation += 1
            operation?.cancel()
            operation = null
            render(isBusy = false)
        }
        val revision = draftRevision
        if (wasCurrent) cancelPendingDraftSave()
        try {
            persist { current ->
                val isCurrent = current.currentConversationId == id
                current.copy(
                    currentConversationId = if (isCurrent) null else current.currentConversationId,
                    draft = if (isCurrent) "" else current.draft,
                    pending = if (isCurrent || current.pending?.conversationId == id) null else current.pending,
                    lastRequest = if (isCurrent || current.lastRequest?.conversationId == id) null else current.lastRequest,
                    conversations = current.conversations.filterNot { it.conversationId == id },
                )
            }
        } catch (cancelled: CancellationException) {
            throw cancelled
        } catch (_: Exception) {
            showStorageError()
            return
        }
        if (wasCurrent) clearDraftIfUnchanged(revision)
        render(
            isBusy = if (cancelsOperation) false else state.value.isBusy,
            error = if (cancelsOperation) null else state.value.error,
        )
    }

    fun resume() {
        visible = true
        if (initialized) recoverIfNeeded() else initialize()
    }

    fun pause() {
        visible = false
        generation += 1
        operation?.cancel()
        operation = null
        render(isBusy = false)
        flushDraftIfDirty()
    }

    private fun recoverIfNeeded() {
        if (!canStart()) return
        val pending = snapshot.pending
        if (pending != null) launchOperation { recover(pending) }
        else if (snapshot.currentConversationId != null) launchOperation { refresh(snapshot.currentConversationId!!) }
    }

    private fun canStart() = initialized && !state.value.isBusy && operation?.isActive != true

    private fun launchOperation(block: suspend () -> Unit) {
        val ticket = ++generation
        render(isBusy = true, error = null)
        operation = scope.launch {
            try {
                block()
            } catch (cancelled: CancellationException) {
                throw cancelled
            } catch (error: Exception) {
                handleFailure(error)
            } finally {
                if (ticket == generation) render(isBusy = false)
            }
        }
    }

    private suspend fun enqueue(request: PendingRequest, submittedRevision: Long? = null) {
        // A durable outbox precedes every POST, including requests with no conversation ID yet.
        val clearingDraft = submittedRevision != null && submittedRevision == draftRevision
        val wasDirty = draftDirty
        if (clearingDraft) cancelPendingDraftSave()
        try {
            persist { it.copy(
                pending = request,
                lastRequest = request,
                draft = if (submittedRevision == draftRevision) "" else draftText,
            ) }
            if (submittedRevision != null) clearDraftIfUnchanged(submittedRevision)
        } catch (cancelled: CancellationException) {
            if (clearingDraft && wasDirty && submittedRevision == draftRevision) draftDirty = true
            throw cancelled
        } catch (_: Exception) {
            if (clearingDraft && wasDirty && submittedRevision == draftRevision) draftDirty = true
            showStorageError()
            return
        }
        render()
        val job = repository.submit(request)
        accept(job, request)
        pollUntilDone(job, request)
    }

    private suspend fun recover(request: PendingRequest) {
        val job = try {
            repository.getRequest(request.payload.requestId)
        } catch (error: ApiException) {
            if (error.statusCode != 404) throw error
            repository.submit(request)
        }
        accept(job, request)
        pollUntilDone(job, request)
    }

    private fun pollDelayMillis(attemptIndex: Int): Long =
        pollBackoffMillis.getOrElse(attemptIndex) { pollIntervalMillis }.coerceAtMost(pollIntervalMillis)

    private suspend fun pollUntilDone(initial: RecommendationJob, request: PendingRequest) {
        var job = initial
        var attempts = 0
        while (job.status.isPending && visible && attempts < maxPollAttempts) {
            delay(pollDelayMillis(attempts))
            attempts += 1
            job = repository.getRequest(request.payload.requestId)
            accept(job, request)
        }
        if (job.status.isPending && visible) {
            render(error = UserFacingError("응답이 평소보다 오래 걸리고 있어요. 잠시 뒤 다시 확인해 주세요.", code = "timeout"))
        }
    }

    private suspend fun accept(job: RecommendationJob, request: PendingRequest) {
        require(job.requestId == request.payload.requestId) { "Unexpected request identity" }
        require(request.conversationId == null || job.conversationId == request.conversationId) { "Unexpected conversation identity" }
        persist { current ->
            val record = current.conversations.firstOrNull { it.conversationId == job.conversationId }
                ?: ConversationRecord(job.conversationId, request.title)
            val turn = ConversationTurn(inputLabel(request.payload), job, request)
            val existing = record.turns.indexOfFirst { it.job.requestId == job.requestId }
            val turns = record.turns.toMutableList().also { if (existing >= 0) it[existing] = turn else it += turn }
            val updated = record.copy(turns = turns)
            current.copy(
                currentConversationId = job.conversationId,
                pending = if (job.status.isPending) request else null,
                conversations = current.conversations.filterNot { it.conversationId == job.conversationId } + updated,
            )
        }
        render(error = if (job.status == JobStatus.FAILED) UserFacingError("추천을 완료하지 못했어요. 다시 시도해 주세요.", code = "failed") else null)
    }

    private suspend fun refresh(id: String) {
        val response = repository.getConversation(id)
        require(response.conversationId == id) { "Unexpected conversation identity" }
        persist { current ->
            val previous = current.conversations.firstOrNull { it.conversationId == id }
            val localTurns = previous?.turns?.associateBy { it.job.requestId }.orEmpty()
            val title = previous?.title ?: response.state["original_question"]?.jsonPrimitive?.content.orEmpty()
            val record = ConversationRecord(id, title, response.requests.map {
                localTurns[it.requestId]?.copy(job = it) ?: ConversationTurn("저장된 요청", it)
            })
            current.copy(conversations = current.conversations.filterNot { it.conversationId == id } + record)
        }
        render(error = null)
    }

    private suspend fun persist(transform: (SessionSnapshot) -> SessionSnapshot) {
        persistence.withLock {
            val updated = transform(snapshot)
            store.save(updated)
            snapshot = updated
        }
    }

    private fun currentRecord() = snapshot.conversations.firstOrNull { it.conversationId == snapshot.currentConversationId }

    private fun render(
        isBusy: Boolean = state.value.isBusy,
        error: UserFacingError? = state.value.error,
        isRestoring: Boolean = state.value.isRestoring,
    ) {
        val record = currentRecord()
        val turns = record?.turns.orEmpty()
        val actualLatest = turns.lastOrNull()?.job
        val awaitingAcceptance = snapshot.pending?.payload?.requestId?.let { it != actualLatest?.requestId } == true
        val latest = if (awaitingAcceptance) null else actualLatest
        val older = if (latest?.status == JobStatus.SUCCEEDED) turns.dropLast(1) else turns
        mutableState.value = ConversationUiState(
            draft = draftText,
            conversationId = snapshot.currentConversationId,
            title = record?.title ?: snapshot.pending?.title.orEmpty(),
            latestJob = latest,
            previousRecommendation = older.lastOrNull { it.job.status == JobStatus.SUCCEEDED }?.job?.result?.recommendation,
            history = turns,
            conversations = snapshot.conversations.asReversed().map { ConversationSummary(it.conversationId, it.title, it.turns.lastOrNull()?.job?.status) },
            isBusy = isBusy,
            error = error,
            isRestoring = isRestoring,
            hasPendingRequest = snapshot.pending != null,
        )
    }

    private suspend fun handleFailure(error: Exception) {
        if (error is ApiException && error.statusCode in setOf(400, 413, 422)) {
            try {
                val revision = draftRevision
                val restored = draftText.ifBlank { snapshot.pending?.payload?.message.orEmpty() }
                persist { it.copy(draft = restored, pending = null) }
                if (draftRevision == revision) {
                    draftText = restored
                    draftRevision += 1
                }
            } catch (cancelled: CancellationException) {
                throw cancelled
            } catch (_: Exception) {
                showStorageError()
                return
            }
        }
        val mapped = when (error) {
            is ApiException -> when (error.statusCode) {
                401 -> UserFacingError("서버 연결 설정의 개발 토큰을 확인해 주세요.", code = "unauthorized")
                404 -> UserFacingError("저장된 요청이나 대화를 찾을 수 없어요.", code = "not_found")
                409 -> UserFacingError("다른 요청이 처리 중이거나 요청이 충돌했어요. 잠시 뒤 다시 확인해 주세요.", code = "conflict")
                413 -> UserFacingError("입력이 너무 길어요. 내용을 줄여 주세요.", false, "validation")
                400, 422 -> UserFacingError("입력 내용을 확인해 주세요. 후보는 최대 10개예요.", false, "validation")
                503 -> UserFacingError("서버가 모델을 준비 중이거나 잠시 사용할 수 없어요. 잠시 뒤 다시 시도해 주세요.", code = "unavailable")
                else -> UserFacingError("서버 응답을 확인하지 못했어요. 다시 시도해 주세요.", code = "server")
            }
            is SerializationException -> UserFacingError("서버 응답 형식을 읽지 못했어요. 앱과 서버 버전을 확인해 주세요.", code = "response")
            is IOException -> UserFacingError("서버에 연결하지 못했어요. 연결을 확인하고 다시 시도해 주세요.")
            else -> UserFacingError("요청을 확인하지 못했어요. 다시 시도해 주세요.", code = "unexpected")
        }
        render(error = mapped)
    }

    private fun showStorageError() {
        render(error = UserFacingError("대화를 기기에 저장하지 못했어요. 저장 공간을 확인해 주세요.", code = "storage"))
    }

    private fun cancelPendingDraftSave() {
        draftDirty = false
        draftSaveJob?.cancel()
        draftSaveJob = null
    }

    private fun flushDraftIfDirty() {
        if (!draftDirty) return
        draftSaveJob?.cancel()
        draftSaveJob = null
        draftDirty = false
        scope.launch(start = CoroutineStart.UNDISPATCHED) {
            withContext(NonCancellable) {
                try {
                    persist { it.copy(draft = draftText) }
                    render()
                } catch (cancelled: CancellationException) {
                    throw cancelled
                } catch (_: Exception) {
                    draftDirty = true
                    showStorageError()
                }
            }
        }
    }

    private fun clearDraftIfUnchanged(revision: Long) {
        if (draftRevision == revision) {
            draftText = ""
            draftRevision += 1
        }
    }

    private fun validate(text: String, candidates: List<String>?, creating: Boolean): String? = when {
        text.length > 2000 -> "질문은 2,000자 이하로 입력해 주세요."
        candidates != null && (candidates.isEmpty() || candidates.size > 10 || candidates.any { it.isBlank() || it.length > 120 }) -> "후보는 1~10개, 각 120자 이하로 입력해 주세요."
        text.isBlank() && (creating || candidates == null) -> "질문이나 바꿀 조건을 입력해 주세요."
        else -> null
    }

    /** Validate only an unambiguous list while answering the server's candidate request. */
    private fun plainCandidateReply(text: String): List<String>? {
        if (state.value.latestJob?.status != JobStatus.NEEDS_CANDIDATES) return null
        val parts = text.split(Regex("[,，、\\n/]")).map { it.trim().trim('\"', '\'') }
        if (parts.size < 2 || parts.any { it.isBlank() }) return null
        val prose = Regex(
            "[.!?。！？]|추천|골라|알려|모르|없어|싫어|싶어|집에서|밖에서|혼자|같이|함께|이내|이상|이하|저렴|예산|조건|\\d+\\s*(?:분|시간|원)",
        )
        return parts.takeUnless { items -> items.any { prose.containsMatchIn(it) } }
    }

    private fun inputLabel(payload: RequestPayload): String = when {
        payload.action == "another" -> "다른 추천"
        payload.skipClarification -> "그냥 추천해 줘"
        !payload.message.isNullOrBlank() -> payload.message
        else -> payload.candidates.orEmpty().joinToString(", ")
    }
}

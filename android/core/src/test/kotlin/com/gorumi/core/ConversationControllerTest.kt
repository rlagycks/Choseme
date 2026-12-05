package com.gorumi.core

import java.io.IOException
import kotlinx.coroutines.ExperimentalCoroutinesApi
import kotlinx.coroutines.delay
import kotlinx.coroutines.test.TestScope
import kotlinx.coroutines.test.advanceTimeBy
import kotlinx.coroutines.test.runCurrent
import kotlinx.coroutines.test.runTest
import org.junit.Assert.*
import org.junit.Test

@OptIn(ExperimentalCoroutinesApi::class)
class ConversationControllerTest {
    private class MemoryStore(var snapshot: SessionSnapshot = SessionSnapshot()) : SessionStore {
        var failSave = false
        var saveDelayMillis = 0L
        val saved = mutableListOf<SessionSnapshot>()
        override suspend fun load() = snapshot
        override suspend fun save(snapshot: SessionSnapshot) {
            if (failSave) throw IOException("disk unavailable")
            delay(saveDelayMillis)
            this.snapshot = snapshot
            saved += snapshot
        }
    }

    private class FakeRepository : RecommendationRepository {
        val submissions = mutableListOf<PendingRequest>()
        val lookups = mutableListOf<String>()
        var submitError: Exception? = null
        var lookupError: Exception? = null
        var status = JobStatus.SUCCEEDED
        var lookupStatus = JobStatus.SUCCEEDED
        var lookupDelayMillis = 0L
        var nextConversationId = "conversation"
        var beforeSubmit: ((PendingRequest) -> Unit)? = null
        override suspend fun ready() = Readiness("ready")
        override suspend fun submit(request: PendingRequest): RecommendationJob {
            submissions += request
            beforeSubmit?.invoke(request)
            submitError?.let { throw it }
            return job(request.payload.requestId, request.conversationId ?: nextConversationId, status)
        }
        override suspend fun getRequest(requestId: String): RecommendationJob {
            lookups += requestId
            if (lookupDelayMillis > 0) delay(lookupDelayMillis)
            lookupError?.let { throw it }
            return job(requestId, "conversation", lookupStatus)
        }
        override suspend fun getConversation(conversationId: String) = ConversationResponse(
            conversationId = conversationId,
            requests = submissions.map { job(it.payload.requestId, conversationId, status) },
        )
    }

    private fun TestScope.controller(
        repository: FakeRepository = FakeRepository(),
        store: MemoryStore = MemoryStore(),
        maxPollAttempts: Int = 60,
        draftDebounceMillis: Long = 300L,
    ): ConversationController {
        val controller = ConversationController(
            repository,
            store,
            backgroundScope,
            100,
            maxPollAttempts,
            draftDebounceMillis = draftDebounceMillis,
        )
        controller.resume()
        runCurrent()
        return controller
    }

    @Test fun `saves exact outbox before posting and publishes actual result`() = runTest {
        val repository = FakeRepository()
        val store = MemoryStore()
        val controller = controller(repository, store)
        repository.beforeSubmit = { assertEquals(it, store.snapshot.pending) }
        controller.updateDraft("저녁 추천")
        runCurrent()
        controller.submit()
        runCurrent()
        assertEquals("저녁 추천", repository.submissions.single().payload.message)
        assertEquals(JobStatus.SUCCEEDED, controller.state.value.latestJob?.status)
        assertEquals("우동", controller.state.value.latestJob?.result?.recommendation?.name)
        assertNull(store.snapshot.pending)
        assertFalse(controller.state.value.isBusy)
        assertEquals("저녁 추천", controller.state.value.title)
    }

    @Test fun `accepted jobs poll the original request without another POST`() = runTest {
        val repository = FakeRepository().apply { status = JobStatus.QUEUED }
        val controller = controller(repository)
        controller.updateDraft("음식 추천")
        runCurrent()
        controller.submit()
        runCurrent()
        assertTrue(controller.state.value.isBusy)
        advanceTimeBy(101)
        runCurrent()
        assertEquals(1, repository.submissions.size)
        assertEquals(repository.submissions.single().payload.requestId, repository.lookups.single())
        assertEquals(JobStatus.SUCCEEDED, controller.state.value.latestJob?.status)
    }

    @Test fun `another keeps conversation and allocates a fresh request id`() = runTest {
        val repository = FakeRepository()
        val controller = controller(repository)
        controller.updateDraft("음식 추천")
        runCurrent()
        controller.submit()
        runCurrent()
        controller.another()
        runCurrent()
        val (first, second) = repository.submissions
        assertNotEquals(first.payload.requestId, second.payload.requestId)
        assertEquals("conversation", second.conversationId)
        assertEquals("another", second.payload.action)
        assertNull(second.payload.message)
        assertEquals(2, controller.state.value.history.size)
    }

    @Test fun `candidate request accepts natural followup in same conversation`() = runTest {
        val repository = FakeRepository().apply { status = JobStatus.NEEDS_CANDIDATES }
        val controller = controller(repository)
        controller.updateDraft("선물 뭐 살까")
        runCurrent()
        controller.submit()
        runCurrent()
        assertEquals(JobStatus.NEEDS_CANDIDATES, controller.state.value.latestJob?.status)
        repository.status = JobStatus.SUCCEEDED
        controller.updateDraft("책, 머그컵, 꽃")
        runCurrent()
        controller.submit()
        runCurrent()
        assertEquals("conversation", repository.submissions.last().conversationId)
        assertEquals("책, 머그컵, 꽃", repository.submissions.last().payload.message)
    }

    @Test fun `explicit candidates and skipping use backend fields`() = runTest {
        val repository = FakeRepository().apply { status = JobStatus.NEEDS_CLARIFICATION }
        val controller = controller(repository)
        controller.updateDraft("선물 골라줘")
        runCurrent()
        controller.submit()
        runCurrent()
        controller.skipClarification()
        runCurrent()
        assertTrue(repository.submissions.last().payload.skipClarification)
        controller.submit(listOf("책", "꽃"))
        runCurrent()
        assertEquals(listOf("책", "꽃"), repository.submissions.last().payload.candidates)
    }

    @Test fun `lost POST response retries same id and payload after 404`() = runTest {
        val repository = FakeRepository().apply { submitError = IOException("network") }
        val store = MemoryStore()
        val controller = controller(repository, store)
        controller.updateDraft("저녁 추천")
        runCurrent()
        controller.submit()
        runCurrent()
        val first = repository.submissions.single()
        assertEquals(first, store.snapshot.pending)
        assertNotNull(controller.state.value.error)
        repository.submitError = null
        repository.lookupError = ApiException(404)
        controller.retry()
        runCurrent()
        assertEquals(first, repository.submissions.last())
        assertEquals(2, repository.submissions.size)
    }

    @Test fun `lost response already stored on server restores without duplicate POST`() = runTest {
        val repository = FakeRepository().apply { submitError = IOException("network") }
        val controller = controller(repository)
        controller.updateDraft("여가 추천")
        runCurrent()
        controller.submit()
        runCurrent()
        controller.retry()
        runCurrent()
        assertEquals(1, repository.submissions.size)
        assertEquals(JobStatus.SUCCEEDED, controller.state.value.latestJob?.status)
    }

    @Test fun `process recreation restores durable outbox and query identity`() = runTest {
        val repository = FakeRepository().apply { submitError = IOException("network") }
        val store = MemoryStore()
        val first = controller(repository, store)
        first.updateDraft("집에서 쉬기")
        runCurrent()
        first.submit()
        runCurrent()
        first.pause()
        val pending = store.snapshot.pending!!
        val restored = controller(repository, store)
        runCurrent()
        assertEquals(pending.payload.requestId, repository.lookups.last())
        assertEquals(1, repository.submissions.size)
        assertEquals(JobStatus.SUCCEEDED, restored.state.value.latestJob?.status)
    }

    @Test fun `pause stops polling and resume retrieves same pending job`() = runTest {
        val repository = FakeRepository().apply {
            status = JobStatus.QUEUED
            lookupStatus = JobStatus.RUNNING
        }
        val controller = controller(repository)
        controller.updateDraft("음식")
        runCurrent()
        controller.submit()
        runCurrent()
        controller.pause()
        advanceTimeBy(1000)
        runCurrent()
        assertTrue(repository.lookups.isEmpty())
        repository.lookupStatus = JobStatus.SUCCEEDED
        controller.resume()
        runCurrent()
        assertEquals(1, repository.lookups.size)
        assertEquals(1, repository.submissions.size)
        assertEquals(JobStatus.SUCCEEDED, controller.state.value.latestJob?.status)
    }

    @Test fun `terminal failed retry uses fresh identity and retains prior success`() = runTest {
        val repository = FakeRepository()
        val controller = controller(repository)
        controller.updateDraft("음식")
        runCurrent()
        controller.submit()
        runCurrent()
        repository.status = JobStatus.FAILED
        controller.another()
        runCurrent()
        assertEquals("우동", controller.state.value.previousRecommendation?.name)
        val failedId = repository.submissions.last().payload.requestId
        repository.status = JobStatus.SUCCEEDED
        controller.retry()
        runCurrent()
        assertNotEquals(failedId, repository.submissions.last().payload.requestId)
        assertEquals("another", repository.submissions.last().payload.action)
    }

    @Test fun `new conversation clears conditions but retains local history index`() = runTest {
        val repository = FakeRepository()
        val controller = controller(repository)
        controller.updateDraft("저녁 추천")
        runCurrent()
        controller.submit()
        runCurrent()
        controller.newConversation()
        runCurrent()
        assertNull(controller.state.value.conversationId)
        assertEquals("", controller.state.value.draft)
        assertEquals(1, controller.state.value.conversations.size)
        controller.updateDraft("집에서 여가")
        runCurrent()
        controller.submit()
        runCurrent()
        assertNull(repository.submissions.last().conversationId)
    }

    @Test fun `double tapping does not submit twice while queued`() = runTest {
        val repository = FakeRepository().apply { status = JobStatus.QUEUED }
        val controller = controller(repository)
        controller.updateDraft("음식")
        runCurrent()
        controller.submit()
        controller.submit()
        runCurrent()
        controller.another()
        runCurrent()
        assertEquals(1, repository.submissions.size)
    }

    @Test fun `invalid blank long or excessive candidates never reach server`() = runTest {
        val repository = FakeRepository()
        val controller = controller(repository)
        controller.submit()
        runCurrent()
        assertNotNull(controller.state.value.error)
        controller.updateDraft("a".repeat(2001))
        runCurrent()
        controller.submit()
        runCurrent()
        controller.updateDraft("골라줘")
        runCurrent()
        controller.submit((1..11).map(Int::toString))
        runCurrent()
        assertTrue(repository.submissions.isEmpty())
        assertEquals("골라줘", controller.state.value.draft)
    }

    @Test fun `storage failure never posts an unpersisted request`() = runTest {
        val store = MemoryStore()
        val repository = FakeRepository()
        val controller = controller(repository, store)
        controller.updateDraft("음식")
        runCurrent()
        store.failSave = true
        controller.submit()
        runCurrent()
        assertTrue(repository.submissions.isEmpty())
        assertNotNull(controller.state.value.error)
    }

    @Test fun `confirmed validation rejection restores editable draft`() = runTest {
        val repository = FakeRepository().apply { submitError = ApiException(422) }
        val store = MemoryStore()
        val controller = controller(repository, store)
        controller.updateDraft("후보 질문")
        runCurrent()
        controller.submit()
        runCurrent()
        assertNull(store.snapshot.pending)
        assertEquals("후보 질문", controller.state.value.draft)
        assertFalse(controller.state.value.isBusy)
    }

    @Test fun `typing updates immediately and old disk writes cannot overwrite newer input`() = runTest {
        val store = MemoryStore()
        val repository = FakeRepository()
        val controller = controller(repository, store, draftDebounceMillis = 0L)
        store.saveDelayMillis = 100
        controller.updateDraft("가")
        assertEquals("가", controller.state.value.draft)
        runCurrent()
        controller.updateDraft("가나다")
        assertEquals("가나다", controller.state.value.draft)
        advanceTimeBy(101)
        runCurrent()
        assertEquals("가나다", controller.state.value.draft)
        controller.submit()
        advanceTimeBy(500)
        runCurrent()
        assertEquals("가나다", repository.submissions.single().payload.message)
    }

    @Test fun `failed request reopened from history can retry original payload`() = runTest {
        val repository = FakeRepository().apply { status = JobStatus.FAILED }
        val controller = controller(repository)
        controller.updateDraft("저녁 추천")
        runCurrent()
        controller.submit()
        runCurrent()
        val failed = repository.submissions.single()
        controller.newConversation()
        runCurrent()
        controller.openConversation("conversation")
        runCurrent()
        repository.status = JobStatus.SUCCEEDED
        controller.retry()
        runCurrent()
        assertEquals(2, repository.submissions.size)
        assertNotEquals(failed.payload.requestId, repository.submissions.last().payload.requestId)
        assertEquals(failed.payload.message, repository.submissions.last().payload.message)
        assertEquals("conversation", repository.submissions.last().conversationId)
    }

    @Test fun `editing after an uncertain response preserves a way to recover the pending request`() = runTest {
        val repository = FakeRepository().apply { submitError = IOException("lost response") }
        val controller = controller(repository)
        controller.updateDraft("음식 추천")
        runCurrent()
        controller.submit()
        runCurrent()
        val request = repository.submissions.single()
        controller.updateDraft("새로 입력하던 내용")
        runCurrent()
        assertTrue(controller.state.value.hasPendingRequest)
        assertFalse(controller.state.value.canSubmit)
        assertEquals(true, controller.state.value.error?.retryable)
        controller.retry()
        runCurrent()
        assertEquals(request.payload.requestId, repository.lookups.single())
        assertEquals(1, repository.submissions.size)
        assertEquals("새로 입력하던 내용", controller.state.value.draft)
    }

    @Test fun `oversized plain candidate replies stay editable and are never posted`() = runTest {
        for (input in listOf(
            (1..11).joinToString(", ") { "후보$it" },
            (1..11).joinToString("\n") { "후보$it" },
            "가".repeat(121) + ", 꽃",
        )) {
            val repository = FakeRepository().apply { status = JobStatus.NEEDS_CANDIDATES }
            val controller = controller(repository)
            controller.updateDraft("선물 뭐 살까")
            runCurrent()
            controller.submit()
            runCurrent()
            controller.updateDraft(input)
            runCurrent()
            controller.submit()
            runCurrent()
            assertEquals("must not POST the invalid list", 1, repository.submissions.size)
            assertEquals(input, controller.state.value.draft)
            assertEquals("validation", controller.state.value.error?.code)
            assertFalse(controller.state.value.hasPendingRequest)
        }
    }

    @Test fun `candidate clarification does not reinterpret ordinary comma conditions as a list`() = runTest {
        val repository = FakeRepository().apply { status = JobStatus.NEEDS_CANDIDATES }
        val controller = controller(repository)
        controller.updateDraft("어떻게 쉴까")
        runCurrent()
        controller.submit()
        runCurrent()
        val conditions = "집에서, 혼자, 30분 이내로, 조용하게, 가볍게, 저렴하게, 쉬운 걸로, 편하게, 쉬면서, 잠깐, 추천해 줘"
        controller.updateDraft(conditions)
        runCurrent()
        controller.submit()
        runCurrent()
        assertEquals(2, repository.submissions.size)
        assertEquals(conditions, repository.submissions.last().payload.message)
        assertNull(repository.submissions.last().payload.candidates)
    }

    @Test fun `forgetConversation on active conversation clears state and persists snapshot`() = runTest {
        val repository = FakeRepository()
        val store = MemoryStore()
        val controller = controller(repository, store)
        controller.updateDraft("저녁 추천")
        runCurrent()
        controller.submit()
        runCurrent()
        repository.submitError = IOException("network")
        controller.another()
        runCurrent()
        controller.updateDraft("추가 조건")
        runCurrent()
        assertEquals("conversation", controller.state.value.conversationId)
        assertNull(controller.state.value.latestJob)
        assertNotNull(controller.state.value.previousRecommendation)
        assertEquals(1, controller.state.value.history.size)
        assertTrue(controller.state.value.hasPendingRequest)
        assertNotNull(store.snapshot.lastRequest)

        controller.forgetConversation("conversation")
        runCurrent()

        assertNull(controller.state.value.conversationId)
        assertNull(controller.state.value.latestJob)
        assertNull(controller.state.value.previousRecommendation)
        assertTrue(controller.state.value.history.isEmpty())
        assertEquals("", controller.state.value.draft)
        assertFalse(controller.state.value.hasPendingRequest)
        assertNull(controller.state.value.error)
        assertTrue(controller.state.value.conversations.isEmpty())
        assertNull(store.snapshot.currentConversationId)
        assertEquals("", store.snapshot.draft)
        assertNull(store.snapshot.pending)
        assertNull(store.snapshot.lastRequest)
        assertTrue(store.snapshot.conversations.isEmpty())
    }

    @Test fun `forgetConversation on non-active conversation preserves active state and draft`() = runTest {
        val repository = FakeRepository().apply { nextConversationId = "conv-1" }
        val store = MemoryStore()
        val controller = controller(repository, store)
        controller.updateDraft("첫 번째 질문")
        runCurrent()
        controller.submit()
        runCurrent()
        controller.newConversation()
        runCurrent()
        repository.nextConversationId = "conv-2"
        controller.updateDraft("두 번째 질문")
        runCurrent()
        controller.submit()
        runCurrent()
        controller.updateDraft("작성 중인 초안")
        advanceTimeBy(300)
        runCurrent()

        controller.forgetConversation("conv-1")
        runCurrent()

        assertEquals("conv-2", controller.state.value.conversationId)
        assertEquals("작성 중인 초안", controller.state.value.draft)
        assertEquals(JobStatus.SUCCEEDED, controller.state.value.latestJob?.status)
        assertEquals(1, controller.state.value.history.size)
        assertEquals(listOf("conv-2"), controller.state.value.conversations.map { it.conversationId })
        assertEquals("conv-2", store.snapshot.currentConversationId)
        assertEquals("작성 중인 초안", store.snapshot.draft)
        assertEquals("두 번째 질문", store.snapshot.lastRequest?.payload?.message)
        assertEquals(listOf("conv-2"), store.snapshot.conversations.map { it.conversationId })
    }

    @Test fun `forgetConversation on active pending polling conversation stops polling and clears busy and pending`() = runTest {
        val repository = FakeRepository().apply { status = JobStatus.QUEUED }
        val store = MemoryStore()
        val controller = controller(repository, store)
        controller.updateDraft("음식 추천")
        runCurrent()
        controller.submit()
        runCurrent()
        assertTrue(controller.state.value.isBusy)
        assertTrue(controller.state.value.hasPendingRequest)

        controller.forgetConversation("conversation")
        runCurrent()
        advanceTimeBy(1000)
        runCurrent()

        assertTrue(repository.lookups.isEmpty())
        assertFalse(controller.state.value.isBusy)
        assertFalse(controller.state.value.hasPendingRequest)
        assertNull(controller.state.value.conversationId)
        assertNull(store.snapshot.pending)
        assertNull(store.snapshot.lastRequest)
        assertTrue(store.snapshot.conversations.isEmpty())
    }

    @Test fun `forgetConversation clears non-active pending and lastRequest for forgotten id`() = runTest {
        val req1 = PendingRequest("conv-1", RequestPayload("req-1", message = "질문 1"), "질문 1")
        val req2 = PendingRequest("conv-2", RequestPayload("req-2", message = "질문 2"), "질문 2")
        val store = MemoryStore(
            SessionSnapshot(
                currentConversationId = "conv-2",
                draft = "유지할 초안",
                pending = req1,
                lastRequest = req1,
                conversations = listOf(
                    ConversationRecord("conv-1", "질문 1", listOf(ConversationTurn("질문 1", job("req-1", "conv-1", JobStatus.QUEUED), req1))),
                    ConversationRecord("conv-2", "질문 2", listOf(ConversationTurn("질문 2", job("req-2", "conv-2", JobStatus.SUCCEEDED), req2))),
                ),
            ),
        )
        val controller = ConversationController(FakeRepository(), store, backgroundScope, 100)
        runCurrent()

        controller.forgetConversation("conv-1")
        runCurrent()

        assertEquals("conv-2", store.snapshot.currentConversationId)
        assertEquals("유지할 초안", store.snapshot.draft)
        assertNull(store.snapshot.pending)
        assertNull(store.snapshot.lastRequest)
        assertEquals(listOf("conv-2"), store.snapshot.conversations.map { it.conversationId })
        assertFalse(controller.state.value.hasPendingRequest)
    }

    @Test fun `forgetConversation reports storage error when persistence fails`() = runTest {
        val repository = FakeRepository()
        val store = MemoryStore()
        val controller = controller(repository, store)
        controller.updateDraft("저녁 추천")
        runCurrent()
        controller.submit()
        runCurrent()
        store.failSave = true

        controller.forgetConversation("conversation")
        runCurrent()

        assertEquals("storage", controller.state.value.error?.code)
        assertFalse(controller.state.value.isBusy)
        assertEquals(listOf("conversation"), store.snapshot.conversations.map { it.conversationId })
    }

    @Test fun `polling stops after maxPollAttempts sets timeout error and allows retry completion`() = runTest {
        val repository = FakeRepository().apply {
            status = JobStatus.QUEUED
            lookupStatus = JobStatus.RUNNING
        }
        val store = MemoryStore()
        val controller = controller(repository, store, maxPollAttempts = 3)
        controller.updateDraft("저녁 추천")
        runCurrent()
        controller.submit()
        runCurrent()
        assertTrue(controller.state.value.isBusy)

        advanceTimeBy(301)
        runCurrent()

        assertEquals(3, repository.lookups.size)
        assertFalse(controller.state.value.isBusy)
        assertEquals("timeout", controller.state.value.error?.code)
        assertEquals(true, controller.state.value.error?.retryable)
        assertTrue(controller.state.value.hasPendingRequest)
        assertNotNull(store.snapshot.pending)

        // Advancing time further does not poll again while timed out.
        advanceTimeBy(500)
        runCurrent()
        assertEquals(3, repository.lookups.size)

        repository.lookupStatus = JobStatus.SUCCEEDED
        controller.retry()
        runCurrent()

        assertEquals(4, repository.lookups.size)
        assertEquals(JobStatus.SUCCEEDED, controller.state.value.latestJob?.status)
        assertNull(controller.state.value.error)
        assertFalse(controller.state.value.hasPendingRequest)
        assertNull(store.snapshot.pending)
    }

    @Test fun `forgetConversation cancels active pending operation even when not currentConversationId`() = runTest {
        val req1 = PendingRequest("conv-1", RequestPayload("req-1", message = "질문 1"), "질문 1")
        val req2 = PendingRequest("conv-2", RequestPayload("req-2", message = "질문 2"), "질문 2")
        val store = MemoryStore(
            SessionSnapshot(
                currentConversationId = "conv-2",
                draft = "유지할 초안",
                pending = req1,
                lastRequest = req1,
                conversations = listOf(
                    ConversationRecord("conv-1", "질문 1", listOf(ConversationTurn("질문 1", job("req-1", "conv-1", JobStatus.QUEUED), req1))),
                    ConversationRecord("conv-2", "질문 2", listOf(ConversationTurn("질문 2", job("req-2", "conv-2", JobStatus.SUCCEEDED), req2))),
                ),
            ),
        )
        val repository = FakeRepository().apply {
            lookupStatus = JobStatus.QUEUED
            lookupDelayMillis = 500
        }
        val controller = controller(repository, store)
        assertTrue(controller.state.value.isBusy)
        assertEquals("conv-2", controller.state.value.conversationId)

        controller.forgetConversation("conv-1")
        runCurrent()
        advanceTimeBy(1000)
        runCurrent()

        assertFalse(controller.state.value.isBusy)
        assertFalse(controller.state.value.hasPendingRequest)
        assertEquals("conv-2", controller.state.value.conversationId)
        assertNull(store.snapshot.pending)
        assertEquals(listOf("conv-2"), store.snapshot.conversations.map { it.conversationId })
    }

    @Test fun `forgetConversation clears error when forgetting non-current conversation whose pending poll failed`() = runTest {
        val req1 = PendingRequest("conv-1", RequestPayload("req-1", message = "질문 1"), "질문 1")
        val req2 = PendingRequest("conv-2", RequestPayload("req-2", message = "질문 2"), "질문 2")
        val store = MemoryStore(
            SessionSnapshot(
                currentConversationId = "conv-2",
                draft = "유지할 초안",
                pending = req1,
                lastRequest = req1,
                conversations = listOf(
                    ConversationRecord("conv-1", "질문 1", listOf(ConversationTurn("질문 1", job("req-1", "conv-1", JobStatus.QUEUED), req1))),
                    ConversationRecord("conv-2", "질문 2", listOf(ConversationTurn("질문 2", job("req-2", "conv-2", JobStatus.SUCCEEDED), req2))),
                ),
            ),
        )
        val repository = FakeRepository().apply {
            lookupError = java.net.SocketTimeoutException("poll timed out")
        }
        val controller = controller(repository, store)
        assertNotNull(controller.state.value.error)
        assertEquals("conv-2", controller.state.value.conversationId)
        assertTrue(controller.state.value.hasPendingRequest)

        controller.forgetConversation("conv-1")
        runCurrent()

        assertNull(controller.state.value.error)
        assertFalse(controller.state.value.isBusy)
        assertFalse(controller.state.value.hasPendingRequest)
        assertEquals("conv-2", controller.state.value.conversationId)
        assertEquals("유지할 초안", controller.state.value.draft)
        assertNull(store.snapshot.pending)
        assertNull(store.snapshot.lastRequest)
        assertEquals(listOf("conv-2"), store.snapshot.conversations.map { it.conversationId })
    }

    @Test fun `adaptive polling uses 200ms then 300ms then 500ms then 750ms backoff`() = runTest {
        val repository = FakeRepository().apply {
            status = JobStatus.QUEUED
            lookupStatus = JobStatus.RUNNING
        }
        val store = MemoryStore()
        val controller = ConversationController(repository, store, backgroundScope, pollIntervalMillis = 750L)
        controller.resume()
        runCurrent()

        controller.updateDraft("저녁 추천")
        advanceTimeBy(300)
        runCurrent()
        controller.submit()
        runCurrent()
        assertEquals(0, repository.lookups.size)

        // 1st poll at 200ms
        advanceTimeBy(199)
        runCurrent()
        assertEquals(0, repository.lookups.size)
        advanceTimeBy(1)
        runCurrent()
        assertEquals(1, repository.lookups.size)

        // 2nd poll at +300ms (500ms total) finishes instead of waiting 1500ms
        advanceTimeBy(299)
        runCurrent()
        assertEquals(1, repository.lookups.size)
        repository.lookupStatus = JobStatus.SUCCEEDED
        advanceTimeBy(1)
        runCurrent()
        assertEquals(2, repository.lookups.size)
        assertEquals(JobStatus.SUCCEEDED, controller.state.value.latestJob?.status)
        assertFalse(controller.state.value.isBusy)

        // Verify full 200 -> 300 -> 500 -> 750 schedule across 4 polls
        repository.lookups.clear()
        repository.status = JobStatus.QUEUED
        repository.lookupStatus = JobStatus.RUNNING
        controller.another()
        runCurrent()

        advanceTimeBy(200); runCurrent(); assertEquals(1, repository.lookups.size)
        advanceTimeBy(299); runCurrent(); assertEquals(1, repository.lookups.size)
        advanceTimeBy(1); runCurrent(); assertEquals(2, repository.lookups.size)
        advanceTimeBy(499); runCurrent(); assertEquals(2, repository.lookups.size)
        advanceTimeBy(1); runCurrent(); assertEquals(3, repository.lookups.size)
        advanceTimeBy(749); runCurrent(); assertEquals(3, repository.lookups.size)
        repository.lookupStatus = JobStatus.SUCCEEDED
        advanceTimeBy(1); runCurrent(); assertEquals(4, repository.lookups.size)
        assertEquals(JobStatus.SUCCEEDED, controller.state.value.latestJob?.status)
    }

    @Test fun `rapid draft updates coalesce into one save after 300ms and pause flushes immediately`() = runTest {
        val store = MemoryStore()
        val controller = controller(store = store)
        store.saved.clear()

        controller.updateDraft("가")
        advanceTimeBy(100)
        runCurrent()
        controller.updateDraft("가나")
        advanceTimeBy(100)
        runCurrent()
        controller.updateDraft("가나다")
        advanceTimeBy(299)
        runCurrent()

        assertTrue(store.saved.isEmpty())
        assertEquals("가나다", controller.state.value.draft)

        advanceTimeBy(1)
        runCurrent()

        assertEquals(1, store.saved.size)
        assertEquals("가나다", store.saved.single().draft)

        store.saved.clear()
        controller.updateDraft("종료 전 초안")
        runCurrent()
        assertTrue(store.saved.isEmpty())

        controller.pause()
        runCurrent()

        assertEquals(1, store.saved.size)
        assertEquals("종료 전 초안", store.saved.single().draft)
    }

    @Test fun `pause flushes unpersisted draft even when scope is cancelled immediately after`() = runTest {
        val store = MemoryStore()
        val childJob = kotlinx.coroutines.SupervisorJob()
        val childScope = kotlinx.coroutines.CoroutineScope(backgroundScope.coroutineContext + childJob)
        val controller = ConversationController(FakeRepository(), store, childScope, pollIntervalMillis = 100L)
        controller.resume()
        runCurrent()

        store.saveDelayMillis = 50
        controller.updateDraft("즉시 플러시")
        runCurrent()
        assertTrue(store.saved.isEmpty())

        controller.pause()
        childJob.cancel()
        advanceTimeBy(50)
        runCurrent()

        assertEquals("즉시 플러시", store.snapshot.draft)
    }

    @Test fun `pause during suspended enqueue persist still flushes unpersisted draft`() = runTest {
        val store = MemoryStore()
        val repository = FakeRepository()
        val controller = controller(repository, store)

        controller.updateDraft("보내기 전 초안")
        runCurrent()
        assertEquals("", store.snapshot.draft)

        store.saveDelayMillis = 100
        controller.submit()
        runCurrent()

        controller.pause()
        advanceTimeBy(200)
        runCurrent()

        assertEquals("보내기 전 초안", store.snapshot.draft)
        assertNull(store.snapshot.pending)
        assertEquals("보내기 전 초안", controller.state.value.draft)
        assertTrue(repository.submissions.isEmpty())
    }

    @Test fun `429 response maps to retryable rate_limited error`() = runTest {
        val repository = FakeRepository().apply { submitError = ApiException(429) }
        val controller = controller(repository)
        controller.updateDraft("점심 추천")
        runCurrent()
        controller.submit()
        runCurrent()
        val error = controller.state.value.error
        assertNotNull(error)
        assertEquals("rate_limited", error!!.code)
        assertTrue(error.retryable)
    }

    companion object {
        private fun job(id: String, conversation: String, status: JobStatus) = RecommendationJob(
            requestId = id, conversationId = conversation, status = status,
            result = if (status == JobStatus.FAILED) null else RecommendationResult(
                status = status, reply = if (status == JobStatus.NEEDS_CANDIDATES) "후보를 알려주세요" else "우동 어때요?",
                recommendation = if (status == JobStatus.SUCCEEDED) Recommendation("udon", "우동", "따뜻해요") else null,
            ),
            error = if (status == JobStatus.FAILED) ServerError("failed", "다시 시도해 주세요") else null,
            createdAt = "2026-11-28T00:00:00Z", updatedAt = "2026-11-28T00:00:00Z",
        )
    }
}

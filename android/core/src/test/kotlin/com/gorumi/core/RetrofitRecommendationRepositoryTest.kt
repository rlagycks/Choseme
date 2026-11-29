package com.gorumi.core

import java.util.concurrent.TimeUnit
import kotlinx.coroutines.test.runTest
import okhttp3.mockwebserver.MockResponse
import okhttp3.mockwebserver.MockWebServer
import org.junit.After
import org.junit.Assert.*
import org.junit.Before
import org.junit.Test

class RetrofitRecommendationRepositoryTest {
    private lateinit var server: MockWebServer
    private lateinit var repository: RecommendationRepository
    @Before fun setup() {
        server = MockWebServer()
        server.start()
        repository = RetrofitRecommendationRepository.create(server.url("/").toString(), "secret-test-token")
    }
    @After fun close() = server.shutdown()

    @Test fun `new conversation sends only create fields and authenticates`() = runTest {
        server.enqueue(MockResponse().setResponseCode(202).setBody(jobJson))
        val result = repository.submit(PendingRequest(null, RequestPayload("request-id", message = "저녁 추천"), "저녁 추천"))
        assertEquals(JobStatus.SUCCEEDED, result.status)
        val request = server.takeRequest()
        assertEquals("/v1/conversations", request.path)
        assertEquals("Bearer secret-test-token", request.getHeader("Authorization"))
        val body = request.body.readUtf8()
        assertTrue(body.contains("request_id"))
        assertTrue(body.contains("저녁 추천"))
        assertFalse(body.contains("skip_clarification"))
        assertFalse(body.contains("action"))
        assertEquals("우동", result.result?.recommendation?.name)
    }

    @Test fun `followup serializes action candidates and skip correctly`() = runTest {
        server.enqueue(MockResponse().setResponseCode(202).setBody(jobJson))
        repository.submit(PendingRequest("conversation", RequestPayload("request-id", candidates = listOf("책", "꽃")), "선물"))
        val request = server.takeRequest()
        assertEquals("/v1/conversations/conversation/requests", request.path)
        assertTrue(request.body.readUtf8().contains("\"candidates\":[\"책\",\"꽃\"]"))
    }

    @Test fun `request lookup and conversation history decode actual server shape`() = runTest {
        server.enqueue(MockResponse().setBody(jobJson))
        assertEquals("request-id", repository.getRequest("request-id").requestId)
        assertEquals("/v1/requests/request-id", server.takeRequest().path)
        server.enqueue(MockResponse().setBody("""{"conversation_id":"conversation","state":{"original_question":"저녁"},"requests":[$jobJson]}"""))
        assertEquals(1, repository.getConversation("conversation").requests.size)
    }

    @Test fun `readiness parses model loading without pretending ready`() = runTest {
        server.enqueue(MockResponse().setResponseCode(503).setBody("""{"status":"model_loading"}"""))
        assertEquals("model_loading", repository.ready().status)
    }

    @Test fun `errors preserve status without leaking response internals`() = runTest {
        for (status in listOf(401, 404, 409, 413, 422, 503)) {
            server.enqueue(MockResponse().setResponseCode(status).setBody("""{"detail":"private database password"}"""))
            try {
                repository.getRequest("request-id")
                fail("Expected ApiException")
            } catch (error: ApiException) {
                assertEquals(status, error.statusCode)
                assertFalse(error.message.orEmpty().contains("private database"))
            }
        }
    }

    @Test fun `redirect does not send developer token to another server`() = runTest {
        MockWebServer().use { destination ->
            destination.start()
            server.enqueue(MockResponse().setResponseCode(302).setHeader("Location", destination.url("/stolen")))
            destination.enqueue(MockResponse().setBody(jobJson))
            try {
                repository.getRequest("request-id")
                fail("A redirect must remain an error")
            } catch (error: ApiException) {
                assertEquals(302, error.statusCode)
            }
            assertNull(destination.takeRequest(100, TimeUnit.MILLISECONDS))
        }
    }

    @Test fun `invalid base URL and blank credentials are rejected`() {
        for (url in listOf("not a url", "file:///tmp/", "http://user:password@example.com/")) {
            assertThrows(IllegalArgumentException::class.java) { RetrofitRecommendationRepository.create(url, "token") }
        }
        assertThrows(IllegalArgumentException::class.java) {
            RetrofitRecommendationRepository.create(server.url("/").toString(), " ")
        }
    }

    companion object {
        private val jobJson = """{"request_id":"request-id","conversation_id":"conversation","status":"succeeded","result":{"status":"succeeded","reply":"우동 어때요?","recommendation":{"id":"food-udon","name":"우동","reason":"따뜻해요","attributes":{"spicy":false}},"metadata":{"backend":"laya","unknown_future":true}},"error":null,"created_at":"2026-11-28T00:00:00Z","updated_at":"2026-11-28T00:00:00Z"}"""
    }
}

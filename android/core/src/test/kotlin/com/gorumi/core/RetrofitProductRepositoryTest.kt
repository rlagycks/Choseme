package com.gorumi.core

import java.util.concurrent.TimeUnit
import kotlinx.coroutines.test.runTest
import okhttp3.mockwebserver.MockResponse
import okhttp3.mockwebserver.MockWebServer
import okhttp3.mockwebserver.RecordedRequest
import org.junit.After
import org.junit.Assert.*
import org.junit.Before
import org.junit.Test

class RetrofitProductRepositoryTest {
    private lateinit var server: MockWebServer
    private lateinit var repository: ProductRepository

    @Before fun setup() {
        server = MockWebServer()
        server.start()
        repository = RetrofitProductRepository.create(server.url("/").toString(), "secret-test-token")
    }

    @After fun close() = server.shutdown()

    private fun respond(body: String, code: Int = 200) =
        server.enqueue(MockResponse().setResponseCode(code).setBody(body))

    private fun respondEmpty(code: Int = 204) = server.enqueue(MockResponse().setResponseCode(code))

    private fun RecordedRequest.assertCall(method: String, path: String, body: String? = null) {
        assertEquals(method, this.method)
        assertEquals(path, this.path)
        assertEquals("Bearer secret-test-token", getHeader("Authorization"))
        if (body != null) assertEquals(body, this.body.readUtf8())
    }

    private suspend fun expectApiError(block: suspend () -> Unit): ApiException {
        try {
            block()
        } catch (error: ApiException) {
            return error
        }
        fail("Expected ApiException")
        throw AssertionError()
    }

    @Test fun `auth config and challenge decode server shape`() = runTest {
        respond("""{"google_enabled":true,"kakao_enabled":false,"development_enabled":true}""")
        assertEquals(AuthConfig(googleEnabled = true, kakaoEnabled = false, developmentEnabled = true), repository.authConfig())
        server.takeRequest().assertCall("GET", "/v1/auth/config")

        respond("""{"challenge_id":"challenge-1","nonce":"nonce-1","unknown_future":1}""")
        assertEquals(AuthChallenge("challenge-1", "nonce-1"), repository.challenge())
        server.takeRequest().assertCall("POST", "/v1/auth/challenges")
    }

    @Test fun `sign in flows send proofs and return sessions`() = runTest {
        val proof = AuthProof("google", "id-token", challengeId = "challenge-1")
        val proofJson = """{"provider":"google","token":"id-token","challenge_id":"challenge-1","confirm":false}"""

        respond(sessionJson)
        assertEquals(expectedSession, repository.exchange(proof))
        server.takeRequest().assertCall("POST", "/v1/auth/exchange", proofJson)

        respond(sessionJson)
        assertEquals("user-1", repository.developmentLogin().userId)
        server.takeRequest().assertCall("POST", "/v1/auth/development", """{"profile":"local"}""")

        respond("""{"expires_at":"2026-12-01T00:00:00Z","user_id":"user-1"}""")
        val current = repository.session()
        assertEquals("", current.accessToken)
        assertEquals(emptyList<String>(), current.providers)
        server.takeRequest().assertCall("GET", "/v1/auth/session")

        respondEmpty()
        repository.logout()
        server.takeRequest().assertCall("POST", "/v1/auth/logout")
    }

    @Test fun `identity linking and account deletion send proof bodies`() = runTest {
        val proof = AuthProof("kakao", "kakao-token", confirm = true)
        val proofJson = """{"provider":"kakao","token":"kakao-token","challenge_id":null,"confirm":true}"""

        respond(sessionJson)
        assertEquals(listOf("google"), repository.link(proof).providers)
        server.takeRequest().assertCall("POST", "/v1/auth/identities", proofJson)

        respond(sessionJson)
        repository.unlink("kakao", proof)
        server.takeRequest().assertCall("DELETE", "/v1/auth/identities/kakao", proofJson)

        respondEmpty()
        repository.deleteAccount(proof)
        server.takeRequest().assertCall("DELETE", "/v1/auth/account", proofJson)
    }

    @Test fun `profile and pet endpoints decode nested profile`() = runTest {
        respond(profileJson)
        val profile = repository.profile()
        assertEquals("2026-11-30", profile.serverDate)
        assertEquals(PetProfile("고루미", "curious", "baby", 3, 1, 10, 20), profile.pet)
        assertEquals(listOf(ChoiceOption("o1", "매운맛")), profile.initialQuestions.single().options)
        assertEquals("o1", profile.initialQuestions.single().answer)
        server.takeRequest().assertCall("GET", "/v1/profile")

        respond(profileJson)
        repository.createPet(CreatePet("고루미", "curious", mapOf("q1" to "o1"), ageConfirmed = true, sharedTrainingConsent = true))
        server.takeRequest().assertCall(
            "POST", "/v1/pet", """{"name":"고루미","temperament":"curious","answers":{"q1":"o1"},"age_confirmed":true,"shared_training_consent":true}""",
        )

        respond(profileJson)
        repository.renamePet("모모")
        server.takeRequest().assertCall("PATCH", "/v1/pet", """{"name":"모모"}""")
    }

    @Test fun `consent and learned tastes endpoints encode and decode server shapes`() = runTest {
        respond("""{"user_id":"user-1","server_date":"2026-11-30","pet":{"name":"고루미","temperament":"curious","stage":"baby","score":3,"today_earned":1,"daily_cap":10,"next_stage_at":20,"age_confirmed":true,"shared_training_consent":true}}""")
        val updated = repository.updateConsent(true)
        assertTrue(updated.pet!!.ageConfirmed)
        assertTrue(updated.pet!!.sharedTrainingConsent)
        server.takeRequest().assertCall("PUT", "/v1/consent", """{"shared_training_consent":true}""")

        val tastesJson = """{"pet_temperament":"curious","enough_evidence":true,"tastes":[{"key":"spicy","label":"매운 음식을 피함","evidence":[{"source_type":"daily","source_id":"d1","meaning":"순한 메뉴 선택","question":"오늘 저녁은?","detail":"우동"}]}],"corrected":[{"key":"sweet","label":"단 음식 선호","corrected_at":"2026-11-30"}]}"""
        respond(tastesJson)
        val tastes = repository.learnedTastes()
        assertEquals("curious", tastes.petTemperament)
        assertTrue(tastes.enoughEvidence)
        assertEquals("spicy", tastes.tastes.single().key)
        assertEquals("daily", tastes.tastes.single().evidence.single().sourceType)
        assertEquals("sweet", tastes.corrected.single().key)
        assertEquals("2026-11-30", tastes.corrected.single().correctedAt)
        server.takeRequest().assertCall("GET", "/v1/tastes")

        respond(tastesJson)
        repository.correctTaste("spicy", "매운 음식을 피함")
        server.takeRequest().assertCall("POST", "/v1/tastes/corrections", """{"key":"spicy","label":"매운 음식을 피함"}""")

        respond(tastesJson)
        repository.restoreTaste("sweet")
        server.takeRequest().assertCall("DELETE", "/v1/tastes/corrections?key=sweet")
    }

    @Test fun `profile without pet decodes defaults`() = runTest {
        respond("""{"user_id":"user-1","server_date":"2026-11-30","pet":null}""")
        val profile = repository.profile()
        assertNull(profile.pet)
        assertEquals(emptyList<InitialQuestion>(), profile.initialQuestions)
    }

    @Test fun `clearing an initial answer sends explicit null`() = runTest {
        respond(profileJson)
        repository.initialAnswer("q1", null)
        server.takeRequest().assertCall("PUT", "/v1/initial-answers/q1", """{"option_id":null}""")
    }

    @Test fun `daily question list honors optional date`() = runTest {
        val listJson = """{"server_date":"2026-11-30","date":"2026-11-29","completed":1,"total":3,"questions":[$summaryJson]}"""
        respond(listJson)
        val daily = repository.dailyQuestions("2026-11-29")
        assertEquals(1, daily.completed)
        assertEquals("오늘 기분은?", daily.questions.single().prompt)
        server.takeRequest().assertCall("GET", "/v1/daily-questions?date=2026-11-29")

        respond(listJson)
        repository.dailyQuestions()
        server.takeRequest().assertCall("GET", "/v1/daily-questions")

        respond("""{"questions":[$summaryJson]}""")
        assertTrue(repository.dailyHistory().questions.single().completed)
        server.takeRequest().assertCall("GET", "/v1/daily-history")
    }

    @Test fun `daily detail endpoints decode detail and send reactions`() = runTest {
        respond(detailJson)
        val detail = repository.dailyDetail("d1")
        assertEquals(PetAnswer("좋아", "밝아서", "laya"), detail.petAnswer)
        assertFalse(detail.ratingEditable)
        assertTrue(detail.answerNeedsConfirmation)
        server.takeRequest().assertCall("GET", "/v1/daily-questions/d1")

        respond(detailJson)
        repository.openDaily("d1")
        server.takeRequest().assertCall("POST", "/v1/daily-questions/d1/open")

        respond(detailJson)
        repository.reactDaily("d1", DailyReaction("rating", null))
        server.takeRequest().assertCall(
            "PUT", "/v1/daily-questions/d1/reactions", """{"kind":"rating","value":null,"confirm_late":false}""",
        )

        respond(detailJson)
        repository.dailyLearning("d1", false)
        server.takeRequest().assertCall("PUT", "/v1/daily-questions/d1/learning", """{"included":false}""")

        respondEmpty()
        repository.deleteDaily("d1")
        server.takeRequest().assertCall("DELETE", "/v1/daily-questions/d1")
    }

    @Test fun `conversation feedback endpoints send explicit values`() = runTest {
        respond("""{"conversations":[{"id":"c1","title":"저녁 추천","status":"succeeded"}]}""")
        assertEquals(ServerConversation("c1", "저녁 추천", "succeeded"), repository.conversations().conversations.single())
        server.takeRequest().assertCall("GET", "/v1/conversations")

        respond(feedbackJson)
        val feedback = repository.feedback("c1")
        assertEquals(mapOf("r1" to "like"), feedback.ratings)
        assertEquals("우동", feedback.actualChoice)
        assertFalse(feedback.learningIncluded)
        server.takeRequest().assertCall("GET", "/v1/conversations/c1/feedback")

        respond(feedbackJson)
        repository.rate("c1", "r1", null)
        server.takeRequest().assertCall("PUT", "/v1/conversations/c1/ratings/r1", """{"value":null}""")

        respond(feedbackJson)
        repository.actualChoice("c1", "우동")
        server.takeRequest().assertCall("PUT", "/v1/conversations/c1/actual-choice", """{"value":"우동"}""")

        respond(feedbackJson)
        repository.conversationLearning("c1", true)
        server.takeRequest().assertCall("PUT", "/v1/conversations/c1/learning", """{"included":true}""")

        respondEmpty()
        repository.deleteConversation("c1")
        server.takeRequest().assertCall("DELETE", "/v1/conversations/c1")
    }

    @Test fun `errors preserve status without leaking response internals`() = runTest {
        for (status in listOf(400, 401, 403, 404, 409, 422, 500)) {
            respond("""{"detail":"private database password"}""", status)
            val error = expectApiError { repository.profile() }
            assertEquals(status, error.statusCode)
            assertFalse(error.message.orEmpty().contains("private database"))
        }
    }

    @Test fun `unit endpoints also surface failures`() = runTest {
        respond("""{"detail":"nope"}""", 403)
        val error = expectApiError { repository.deleteDaily("d1") }
        assertEquals(403, error.statusCode)
    }

    @Test fun `missing body on a required response is a bad gateway`() = runTest {
        respondEmpty(204)
        val error = expectApiError { repository.session() }
        assertEquals(502, error.statusCode)
    }

    @Test fun `redirect does not send token to another server`() = runTest {
        MockWebServer().use { destination ->
            destination.start()
            server.enqueue(MockResponse().setResponseCode(302).setHeader("Location", destination.url("/stolen")))
            destination.enqueue(MockResponse().setBody(sessionJson))
            val error = expectApiError { repository.session() }
            assertEquals(302, error.statusCode)
            assertNull(destination.takeRequest(100, TimeUnit.MILLISECONDS))
        }
    }

    @Test fun `missing token sends no authorization header and base path is normalized`() = runTest {
        val anonymous = RetrofitProductRepository.create(server.url("/api").toString())
        respond("""{"google_enabled":false}""")
        assertFalse(anonymous.authConfig().googleEnabled)
        val request = server.takeRequest()
        assertEquals("/api/v1/auth/config", request.path)
        assertNull(request.getHeader("Authorization"))
    }

    @Test fun `invalid base URL and token are rejected`() {
        val base = server.url("/").toString()
        for (url in listOf("not a url", "http://user:password@example.com/", "http://example.com/?x=1", "http://example.com/#frag")) {
            assertThrows(IllegalArgumentException::class.java) { RetrofitProductRepository.create(url, "token") }
        }
        for (token in listOf(" ", "bad token", "tab\ttoken", "토큰")) {
            assertThrows(IllegalArgumentException::class.java) { RetrofitProductRepository.create(base, token) }
        }
    }

    companion object {
        private const val sessionJson =
            """{"access_token":"issued-token","expires_at":"2026-12-01T00:00:00Z","user_id":"user-1","providers":["google"]}"""
        private val expectedSession = AuthSession("issued-token", "2026-12-01T00:00:00Z", "user-1", listOf("google"))
        private const val profileJson =
            """{"user_id":"user-1","server_date":"2026-11-30","pet":{"name":"고루미","temperament":"curious","stage":"baby","score":3,"today_earned":1,"daily_cap":10,"next_stage_at":20},"initial_questions":[{"id":"q1","prompt":"좋아하는 맛은?","options":[{"id":"o1","text":"매운맛"}],"answer":"o1","first_answered_date":"2026-11-30","editable":true}]}"""
        private const val summaryJson =
            """{"id":"d1","provided_date":"2026-11-30","prompt":"오늘 기분은?","completed":true,"deleted":false,"learning_included":true}"""
        private const val detailJson =
            """{"id":"d1","provided_date":"2026-11-29","prompt":"오늘 기분은?","completed":true,"deleted":false,"learning_included":true,"options":[{"id":"o1","text":"좋아"}],"server_date":"2026-11-30","pet_answer":{"text":"좋아","reason":"밝아서","backend":"laya"},"rating":"like","answer":"o1","rating_editable":false,"answer_editable":true,"rating_needs_confirmation":false,"answer_needs_confirmation":true}"""
        private const val feedbackJson = """{"ratings":{"r1":"like"},"actual_choice":"우동","learning_included":false}"""
    }
}

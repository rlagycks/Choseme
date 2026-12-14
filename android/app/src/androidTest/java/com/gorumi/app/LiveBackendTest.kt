package com.gorumi.app

import android.graphics.Bitmap
import androidx.compose.ui.semantics.SemanticsProperties
import androidx.compose.ui.semantics.getOrNull
import androidx.compose.ui.state.ToggleableState
import androidx.compose.ui.test.assertIsEnabled
import androidx.compose.ui.test.hasScrollToNodeAction
import androidx.compose.ui.test.hasTestTag
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.compose.ui.test.onAllNodesWithTag
import androidx.compose.ui.test.onAllNodesWithText
import androidx.compose.ui.test.onNodeWithTag
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performClick
import androidx.compose.ui.test.performScrollTo
import androidx.compose.ui.test.performScrollToNode
import androidx.compose.ui.test.performTextClearance
import androidx.compose.ui.test.performTextReplacement
import androidx.test.platform.app.InstrumentationRegistry
import com.gorumi.core.JobStatus
import com.gorumi.core.RecommendationJob
import com.gorumi.core.SessionSnapshot
import java.io.File
import kotlinx.coroutines.runBlocking
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.buildJsonArray
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.put
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotEquals
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertTrue
import org.junit.Assume.assumeTrue
import org.junit.Rule
import org.junit.Test
import org.junit.rules.RuleChain
import org.junit.rules.TestRule
import org.junit.runners.model.Statement

/** Opt-in real Android UI → FastAPI → PostgreSQL/Laya journey. No fake repository or embedded token. */
class LiveBackendTest {
    private val compose = createAndroidComposeRule<MainActivity>()
    private val liveOnly = TestRule { base, _ ->
        object : Statement() {
            override fun evaluate() {
                assumeTrue(
                    "Supply runLiveBackend=true and provision the debug app connection first.",
                    InstrumentationRegistry.getArguments().getString("runLiveBackend") == "true",
                )
                base.evaluate()
            }
        }
    }

    @get:Rule val rules: RuleChain = RuleChain.outerRule(liveOnly).around(compose)

    private val context get() = InstrumentationRegistry.getInstrumentation().targetContext
    private val json = Json { ignoreUnknownKeys = true }
    private lateinit var sessionFile: File

    @Test fun recommendationsCandidatesRecreationAndHistoryUseTheRealBackend() {
        val connection = AppSettingsStore(context).load()
        assertNotNull("Provision the debug app connection before running live tests.", connection)
        enterMainAsLiveAccount()
        val account = runBlocking { AccountSessionStore(context).load(connection!!.baseUrl) }
        assertNotNull("The app reached MAIN without a stored account session.", account)
        // The app keeps one conversation cache per (server, account), not per connection token.
        sessionFile = File(context.noBackupFilesDir, "session-${accountNamespace(connection!!.baseUrl, account!!.userId)}.json")

        compose.onNodeWithTag("nav_home").performClick()
        compose.onNodeWithTag("home_ask").performScrollTo().performClick()
        startFreshQuestion()

        send("매운 거 빼고 간단한 저녁 추천해 줘")
        val food = awaitResult(JobStatus.SUCCEEDED)
        val foodChoice = food.result!!.recommendation!!
        assertEquals("laya", food.result!!.metadata["backend"]?.jsonPrimitive?.content)
        compose.onNodeWithText(foodChoice.name, useUnmergedTree = true).assertExists()
        capture("food-recommendation")

        compose.onNodeWithTag("ask_another").performScrollTo().assertIsEnabled().performClick()
        val another = awaitResult(JobStatus.SUCCEEDED, food.requestId)
        assertEquals(food.conversationId, another.conversationId)
        assertNotEquals(foodChoice.id, another.result!!.recommendation!!.id)
        assertNotEquals(foodChoice.experienceGroup, another.result!!.recommendation!!.experienceGroup)
        assertEquals(2, snapshot().conversations.single { it.conversationId == food.conversationId }.turns.size)

        startFreshQuestion()
        send("선물로 뭘 살까?")
        val needsCandidates = awaitResult(JobStatus.NEEDS_CANDIDATES)
        assertNotEquals(food.conversationId, needsCandidates.conversationId)
        compose.onNodeWithText("후보를 기다리고 있어요").assertExists()
        capture("candidate-request")

        send("책, 머그컵, 꽃")
        val gift = awaitResult(JobStatus.SUCCEEDED, needsCandidates.requestId)
        val giftChoice = gift.result!!.recommendation!!
        assertEquals(needsCandidates.conversationId, gift.conversationId)
        assertTrue(giftChoice.name in setOf("책", "머그컵", "꽃"))
        assertEquals("laya", gift.result!!.metadata["backend"]?.jsonPrimitive?.content)
        compose.onNodeWithText(giftChoice.name, useUnmergedTree = true).assertExists()
        capture("candidate-result")

        val idsBeforeRecreation = storedRequestIds()
        compose.activityRule.scenario.recreate()
        compose.waitUntil(30_000) {
            compose.onAllNodesWithTag("latest_recommendation").fetchSemanticsNodes().isNotEmpty()
        }
        compose.onNodeWithText(giftChoice.name, useUnmergedTree = true).assertExists()
        assertEquals(gift.requestId, latestJob()?.requestId)
        assertEquals(idsBeforeRecreation, storedRequestIds())

        // Open a DIFFERENT stored conversation: merely returning to the active gift would miss a
        // tab-resume race that starts refreshing gift before openConversation(food) can execute.
        compose.onNodeWithTag("nav_pet").performClick()
        openStoredConversation(food.conversationId)
        compose.waitUntil(30_000) { snapshot().currentConversationId == food.conversationId }
        compose.waitUntil(30_000) {
            compose.onAllNodesWithTag("latest_recommendation").fetchSemanticsNodes().isNotEmpty()
        }
        compose.onNodeWithText(another.result!!.recommendation!!.name, useUnmergedTree = true).assertExists()
        assertEquals(another.requestId, latestJob()?.requestId)
        assertEquals(idsBeforeRecreation, storedRequestIds())
        capture("resumed-food-record")

        send("더 저렴하게")
        val cheaper = awaitResult(JobStatus.SUCCEEDED, another.requestId)
        assertEquals(food.conversationId, cheaper.conversationId)
        assertEquals("laya", cheaper.result!!.metadata["backend"]?.jsonPrimitive?.content)
        compose.onNodeWithText(cheaper.result!!.recommendation!!.name, useUnmergedTree = true).assertExists()
        capture("condition-change")

        startFreshQuestion()
        send("집에서 혼자 30분 안에 할 여가 추천해 줘")
        val leisure = awaitResult(JobStatus.SUCCEEDED)
        assertNotEquals(food.conversationId, leisure.conversationId)
        assertEquals("laya", leisure.result!!.metadata["backend"]?.jsonPrimitive?.content)
        compose.onNodeWithText(leisure.result!!.recommendation!!.name, useUnmergedTree = true).assertExists()
        capture("leisure-recommendation")
        compose.onNodeWithTag("nav_pet").performClick()
        capture("pet-records")
        compose.onNodeWithTag("nav_home").performClick()
        capture("home")

        val report = buildJsonObject {
            put("backend", "laya")
            put("food", foodChoice.name)
            put("another", another.result!!.recommendation!!.name)
            put("candidateSelection", giftChoice.name)
            put("conditionChange", cheaper.result!!.recommendation!!.name)
            put("leisure", leisure.result!!.recommendation!!.name)
            put("sameRequestAfterRecreation", true)
            put("openedDifferentStoredConversation", true)
            put("noExtraRequestsOnRecreationOrHistoryOpen", true)
            put("requestIds", buildJsonArray {
                listOf(food, another, needsCandidates, gift, cheaper, leisure).forEach { add(kotlinx.serialization.json.JsonPrimitive(it.requestId)) }
            })
        }
        artifactDirectory().resolve("live-backend.json").writeText(report.toString())
    }

    /**
     * The app opens on LOGIN, ONBOARDING or MAIN depending on what the device already stores.
     * Use the server's development login (debug build + dev auth enabled + connection token) and,
     * for a new account, finish onboarding with the minimum required answers.
     */
    private fun enterMainAsLiveAccount() {
        val settled = listOf("nav_home", "login_development", "login_google", "onboarding_next", "pet_name_input", "product_error")
        compose.waitUntil(30_000) { settled.any(::exists) }
        if (exists("product_error") && !exists("nav_home")) {
            throw AssertionError("The app could not reach the real backend before MAIN.")
        }
        if (exists("login_google")) {
            assertTrue(
                "Enable development login on the server and provision the connection token to run live tests.",
                exists("login_development"),
            )
            waitForEnabled("login_development")
            compose.onNodeWithTag("login_development").performScrollTo().performClick()
            compose.waitUntil(30_000) { listOf("nav_home", "onboarding_next", "pet_name_input", "product_error").any(::exists) }
            if (exists("product_error") && !exists("nav_home")) throw AssertionError("Development login failed on the real backend.")
        }
        if (!exists("nav_home")) completeOnboarding()
        compose.waitUntil(30_000) { exists("nav_home") }
    }

    private fun completeOnboarding() {
        if (exists("temperament_calm")) {
            compose.onNodeWithTag("temperament_calm").performScrollTo().performClick()
            waitForEnabled("onboarding_next")
            compose.onNodeWithTag("onboarding_next").performScrollTo().performClick()
        }
        if (!exists("pet_name_input")) {
            // Step 2 of 3: initial taste questions are optional; skip them.
            waitForEnabled("onboarding_next")
            compose.onNodeWithTag("onboarding_next").performScrollTo().performClick()
        }
        compose.waitUntil(30_000) { exists("pet_name_input") }
        compose.onNodeWithTag("pet_name_input").performScrollTo().performTextReplacement("라이브")
        val ageConfirm = compose.onNodeWithTag("onboarding_age_confirm").performScrollTo()
        if (ageConfirm.fetchSemanticsNode().config.getOrNull(SemanticsProperties.ToggleableState) != ToggleableState.On) {
            ageConfirm.performClick()
        }
        waitForEnabled("create_pet")
        compose.onNodeWithTag("create_pet").performScrollTo().performClick()
    }

    /** Records sit below the pet card in a LazyColumn, so they may not be composed until scrolled to. */
    private fun openStoredConversation(id: String) {
        val tag = "conversation_$id"
        compose.waitUntil(30_000) {
            runCatching { compose.onNode(hasScrollToNodeAction()).performScrollToNode(hasTestTag(tag)) }.isSuccess
        }
        compose.onNodeWithTag(tag).performClick()
    }

    private fun exists(tag: String) = compose.onAllNodesWithTag(tag).fetchSemanticsNodes().isNotEmpty()

    private fun startFreshQuestion() {
        waitForEnabled("new_question")
        compose.onNodeWithTag("ask_input").performTextClearance()
        compose.onNodeWithTag("new_question").performClick()
        if (compose.onAllNodesWithText("새 질문 시작").fetchSemanticsNodes().isNotEmpty()) {
            compose.onNodeWithText("새 질문 시작").performClick()
        }
        compose.waitUntil(30_000) { snapshot().currentConversationId == null && snapshot().pending == null }
        waitForEnabled("ask_input")
    }

    private fun send(message: String) {
        compose.onNodeWithTag("ask_input").performTextReplacement(message)
        waitForEnabled("ask_submit")
        compose.onNodeWithTag("ask_submit").performClick()
    }

    private fun awaitResult(expected: JobStatus, previousRequestId: String? = null): RecommendationJob {
        compose.waitUntil(30_000) {
            val job = latestJob()
            if (job != null && job.requestId != previousRequestId && job.status == JobStatus.FAILED) {
                throw AssertionError("Real backend failed: ${job.error?.code}")
            }
            job != null && job.requestId != previousRequestId && job.status == expected && snapshot().pending == null
        }
        compose.waitForIdle()
        return requireNotNull(latestJob())
    }

    private fun waitForEnabled(tag: String) {
        compose.waitUntil(30_000) {
            compose.onAllNodesWithTag(tag).fetchSemanticsNodes().singleOrNull()?.config?.contains(SemanticsProperties.Disabled) == false
        }
    }

    // Read the finished base file directly. Opening a second AtomicFile while its owner writes
    // could recover/remove the owner's .new file; the base file is replaced atomically instead.
    private fun snapshot(): SessionSnapshot = if (sessionFile.exists()) {
        json.decodeFromString<SessionSnapshot>(sessionFile.readText())
    } else SessionSnapshot()

    private fun latestJob(): RecommendationJob? {
        val value = snapshot()
        return value.conversations.singleOrNull { it.conversationId == value.currentConversationId }?.turns?.lastOrNull()?.job
    }

    private fun storedRequestIds() = snapshot().conversations.flatMap { it.turns }.map { it.job.requestId }.toSet()

    private fun artifactDirectory() = File(context.filesDir, "e2e-artifacts").also { it.mkdirs() }

    private fun capture(name: String) {
        compose.waitForIdle()
        InstrumentationRegistry.getInstrumentation().uiAutomation.takeScreenshot()?.let { bitmap ->
            artifactDirectory().resolve("$name.png").outputStream().use { bitmap.compress(Bitmap.CompressFormat.PNG, 100, it) }
            bitmap.recycle()
        }
    }
}

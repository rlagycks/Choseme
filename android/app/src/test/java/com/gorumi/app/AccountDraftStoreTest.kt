package com.gorumi.app

import com.gorumi.app.ui.OnboardingUi
import java.io.File
import kotlinx.coroutines.runBlocking
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder

class AccountDraftStoreTest {
    @get:Rule val temp = TemporaryFolder()

    @Test fun saveOnboardingAndLoadRestoresAllFields() = runBlocking {
        val file = File(temp.root, "drafts.json")
        val writer = AccountDraftStore(file)
        val expected = OnboardingUi(
            step = 2,
            name = "고르미",
            temperament = "calm",
            answers = mapOf("q1" to "a1", "q2" to "a2"),
            ageConfirmed = true,
            sharedTrainingConsent = true,
        )

        writer.saveOnboarding(expected)
        val loaded = AccountDraftStore(file).load()

        assertEquals(expected, loaded)
    }

    @Test fun loadDefaultsMissingConsentFlagsToFalse() = runBlocking {
        val file = File(temp.root, "legacy-drafts.json")
        file.writeText("""{"step":1,"name":"고르미","temperament":"curious","answers":{"q1":"o1"}}""")

        val loaded = AccountDraftStore(file).load()

        assertEquals(1, loaded.step)
        assertEquals("고르미", loaded.name)
        assertEquals("curious", loaded.temperament)
        assertEquals(mapOf("q1" to "o1"), loaded.answers)
        assertFalse(loaded.ageConfirmed)
        assertFalse(loaded.sharedTrainingConsent)
    }

    @Test fun saveDraftAndReadDraftSupportsDailyAndActualScopesAndOverwriting() = runBlocking {
        val file = File(temp.root, "drafts.json")
        val store = AccountDraftStore(file)

        assertEquals("", store.readDraft("daily", "q1"))
        assertEquals("", store.readDraft("actual", "c1"))

        store.saveDraft("daily", "q1", "첫 번째 초안")
        store.saveDraft("actual", "c1", "실제 선택 초안")
        assertEquals("첫 번째 초안", store.readDraft("daily", "q1"))
        assertEquals("실제 선택 초안", store.readDraft("actual", "c1"))

        store.saveDraft("daily", "q1", "수정된 초안")
        store.saveDraft("actual", "c1", "")

        val reloaded = AccountDraftStore(file).apply { load() }
        assertEquals("수정된 초안", reloaded.readDraft("daily", "q1"))
        assertEquals("", reloaded.readDraft("actual", "c1"))

        reloaded.saveDraft("daily", "q1", "")
        assertEquals("", reloaded.readDraft("daily", "q1"))
    }

    @Test fun clearRemovesStoredDraftFileAndInMemoryState() = runBlocking {
        val file = File(temp.root, "drafts.json")
        val store = AccountDraftStore(file)
        store.saveOnboarding(OnboardingUi(step = 1, name = "고르미", temperament = "calm", ageConfirmed = true))
        store.saveDraft("daily", "q1", "임시 답변")
        assertTrue(file.exists())

        store.clear()

        assertFalse(file.exists())
        assertEquals("", store.readDraft("daily", "q1"))
        assertEquals(OnboardingUi(), store.load())
    }
}

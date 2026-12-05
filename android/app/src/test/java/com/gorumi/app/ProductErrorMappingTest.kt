package com.gorumi.app

import androidx.credentials.exceptions.NoCredentialException
import com.gorumi.core.ApiException
import java.io.IOException
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class ProductErrorMappingTest {
    @Test fun mapsNoCredentialAndNetworkAndRateLimitErrorsClearly() {
        assertTrue(mapProductErrorMessage(NoCredentialException()).contains("Google 계정"))
        assertTrue(mapProductErrorMessage(IOException("timeout")).contains("네트워크"))
        assertTrue(mapProductErrorMessage(ApiException(429)).contains("요청이 너무 많아요"))
    }

    @Test fun mapsOAuthActionSpecific409And401Messages() {
        val conflict = ApiException(409)
        assertTrue(mapProductErrorMessage(conflict, "link").contains("이미 다른 계정에 연결"))
        assertTrue(mapProductErrorMessage(conflict, "unlink").contains("한 가지 이상"))
        assertTrue(mapProductErrorMessage(conflict, "login").contains("동시에 변경"))
        assertTrue(mapProductErrorMessage(conflict, null).contains("새로고침"))

        assertTrue(mapProductErrorMessage(ApiException(401), "unlink").contains("본인 확인"))
        assertTrue(mapProductErrorMessage(ApiException(401), "delete").contains("본인 확인"))
        assertTrue(mapProductErrorMessage(ApiException(401), null).contains("다시 로그인"))
    }

    @Test fun preservesStandardStatusMappings() {
        assertEquals("이 기록을 찾을 수 없어요. 목록을 새로 불러와 주세요.", mapProductErrorMessage(ApiException(404)))
        assertEquals("입력 내용과 편집 가능 날짜를 확인해 주세요.", mapProductErrorMessage(ApiException(422)))
        assertEquals("입력 내용과 편집 가능 날짜를 확인해 주세요.", mapProductErrorMessage(ApiException(400)))
        assertEquals("서버나 로그인 연결이 아직 준비되지 않았어요. 잠시 뒤 다시 시도해 주세요.", mapProductErrorMessage(ApiException(503)))
        assertEquals("처리 결과를 확인하지 못했어요. 입력은 유지되니 다시 시도해 주세요.", mapProductErrorMessage(ApiException(500)))
    }
}

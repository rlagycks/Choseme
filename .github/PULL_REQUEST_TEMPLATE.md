## 작업 유형
- [ ] `feat`: 새로운 기능 추가
- [ ] `fix`: 버그 수정
- [ ] `refactor`: 리팩토링
- [ ] `test`: 테스트 추가 및 보완
- [ ] `chore` / `ci`: 설정, 빌드, CI, 의존성 변경

## 변경 영역
- [ ] Backend (`/backend`)
- [ ] Android (`/android`)
- [ ] CI / Config (`.github`, `.gitignore`, Docker)

## 주요 변경 사항
<!-- 변경된 핵심 내용을 요약해 주세요. -->
- 

## 테스트 및 검증 체크리스트
- [ ] Backend: `uv run pytest --cov=gorumi --cov-fail-under=80` 통과
- [ ] Backend: `uv run ruff check --select F,B,UP .` 통과
- [ ] Android: `./gradlew :core:check :app:testDebugUnitTest :app:lintDebug` 통과
- [ ] `.env`, API 토큰, 빌드 산출물, 불필요한 문서가 커밋에 포함되지 않음 확인

## 관련 이슈
<!-- 예: Closes #12 -->

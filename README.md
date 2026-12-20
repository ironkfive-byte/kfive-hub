# K-POP POB·팬싸·럭키드로우 자동 수집 및 디스코드 알림 허브 (`chart.i-5.co.kr`)

국내·글로벌 K-POP 음반 판매처의 특전(POB), 팬싸인회, 럭키드로우 **메타데이터만** 안전하게 수집해 표준 JSON(`data/pob_data.json`)으로 정규화하고, **디스코드 웹훅(Embed 카드)** 알림과 GitHub Actions 무료 스케줄링을 수행하는 플러그인형 파이썬 수집기입니다.

## 1. 로컬 테스트 실행
```bash
pip install -r requirements.txt
cp .env.example .env   # 디스코드 웹훅 URL 2개 입력 (미입력 시 콘솔 미리보기 모드로 동작)
python main.py
```

## 2. GitHub Actions 무료 자동화 설정 (하루 4회 KST 09·13·18·22시)
1. GitHub 저장소 생성 후 이 폴더 전체를 업로드(push)합니다.
2. 저장소 **Settings → Secrets and variables → Actions → New repository secret**에 아래 **2개만** 등록합니다.
   - `DISCORD_FAN_WEBHOOK_URL`: 글로벌 팬덤 알림 채널 웹훅 URL
   - `DISCORD_ADMIN_WEBHOOK_URL`: 관리자 비공개 에러 경보 채널 웹훅 URL
3. **Actions** 탭에서 `Collect K-POP POB & Fansign Data` 워크플로우의 **Run workflow**를 눌러 1회 수동 검증합니다.

## 3. 판매처 확장 및 수익화 운영 가이드
- **카페24·고도몰·메이크샵 신규 몰 추가**: `config/sites.json`의 `sites` 배열에 `"parser_type": "cafe24"` 블록 1개만 추가하면 파이썬 코드 수정 없이 즉시 수집됩니다.
- **K-FIVE 단독 예판 / 스폰서 / 제휴 링크 등록**: `config/manual_events.json`에 이벤트를 등록하면 `main.py` 실행 시 자동 병합되며, `is_kfive_exclusive` → `is_sponsored` 순으로 `pob_data.json` 최상단에 자동 고정됩니다.

# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

# 13F Portfolio Tracker

미국 투자 거장 14명의 SEC 13F-HR 공시를 EDGAR에서 수집해 시그널·종합 점수·백테스트로 가공하고, 정적 SPA와 Quarto 리포트로 보여주는 개인용 Python 도구. Phase 0~5 완료 — 진행 현황·데이터 규모·백테스트 수치는 `README.md`에 기록한다.

## Read First

작업이 아래에 해당하면 코드를 고치기 전에 해당 문서를 먼저 읽는다.

- 단계별로 읽고 쓰는 테이블, 모듈 책임, web·LLM 계층 구조, 설계 문서 지도 → `_claude_docs/ARCHITECTURE.md`
- DuckDB 테이블 의미, JSON export 형태, `config/` 형식, 환경변수 → `_claude_docs/DATA_FORMATS.md`
- 새 분기 반영, 매니저 CIK 변경·추가·제외, 전략·시그널·스키마·SPA·CLI·LLM 프롬프트 변경 → `_claude_docs/WORKFLOWS.md`
- 테스트 실패·skip, 수집·가격 누락, 백테스트 수치 이상, SPA·`/api/ask`·Gemini 오류, DuckDB·`uv sync` 파일 잠금 → `_claude_docs/TROUBLESHOOTING.md`
- 어떤 값을 backend와 frontend 중 어디서 계산하는지 → `_claude_docs/FRONTEND_PARITY.md`
- 공식·정책의 설계 근거 → `docs/superpowers/specs/2026-05-20-13f-tracker-design.md` (Phase 0~4), `docs/superpowers/plans/2026-05-22-13f-frontend-migration.md` (Phase 5)
- EDGAR 요청 규약, 13F XML 구조 → `참고/edgar_notes.md`
- SPA 디자인 토큰·화면 명세 → `handoff/README.md` §4–5, `handoff/design/` (git 미추적 로컬 자료)

## Commands

모든 명령은 저장소 루트에서 실행한다 — CLI가 `config/`, `data/`, `src/thirteen_f/web/data/`, `reports/quarto/`를 cwd 기준 상대경로로 쓰고 `.env`도 cwd에서 읽는다.

```bash
uv sync
cp .env.example .env                        # SEC_USER_AGENT 필수 (비면 load_settings()가 ValueError)
uv run python scripts/init_db.py            # 13 테이블 생성 + 기존 DB 마이그레이션, 재실행 안전

uv run thirteen-f collect --start 2024Q1    # 기본값 2011Q1 — 기존 DB와 같은 시작 분기를 명시
uv run thirteen-f check-filings             # DB에 없는 13F-HR 원본 → 목록 + exit 3 (없음 0, 확인 실패 2)
uv run thirteen-f analyze                   # signals·consensus·total_scores를 지우고 전체 재계산
uv run thirteen-f backtest --all            # 기본 8개(Buffett·Druckenmiller 복제 포함), 실행마다 run 누적. --start 기본값 = 첫 13F 공개일
uv run thirteen-f backtest --strategy ScoreTopK
uv run python scripts/sweep_backtests.py    # 파라미터 탐색 — DB 사본(data/sweep/)에서 실행, 결과 CSV
uv run thirteen-f targets --strategy ConsensusTopK    # 지금 이 전략의 목표 비중 (매매 목록 확인)
uv run thirteen-f record-targets            # 기본 전략의 오늘 목표를 target_log에 쌓는다 (update가 analyze 뒤에 부른다)
uv run thirteen-f export                    # DuckDB → src/thirteen_f/web/data/*.json
uv run thirteen-f serve                     # http://127.0.0.1:8765, 장시간 실행이라 update에 없음
uv run thirteen-f report --latest --open    # Quarto CLI + `uv sync --extra report` 필요 → reports/output/_latest/
uv run thirteen-f update                    # collect(DB 최소 분기부터, --start로 변경) → analyze → record-targets → backtest --all → export → report, --skip-* 로 제외

uv run pytest tests/unit                    # 회귀 기준: 304건, 약 45초, 네트워크 불필요
uv run pytest tests/unit/web/test_server.py::test_root_serves_static_index_html   # 단일 테스트
uv run pytest tests/unit -k consensus       # 키워드 필터
uv run pytest tests/integration             # 4건 (= -m integration), collect e2e는 VCR 카세트가 없으면 skip

uv run ruff check src tests scripts          # 0건이 기준 (CI와 같은 명령)
uv run mypy src/thirteen_f
```

## Architecture

DuckDB 파일 하나(`data/13f.duckdb`, git 밖)가 단계 사이의 유일한 연결점이다. 단계끼리는 함수를 호출하지 않고 앞 단계가 남긴 테이블만 읽으므로, 필요한 테이블만 있으면 어느 단계든 단독으로 다시 실행할 수 있다.

```
managers.yaml·EDGAR·OpenFIGI·yfinance ─ collect ─▶ managers, filings, holdings, cusip_ticker_map, prices
                                         analyze ─▶ signals_quarterly, consensus_quarterly, total_scores
                                  record-targets ─▶ target_log (쌓기만)
                                        backtest ─▶ backtest_runs, _curves, _metrics, _holdings
DuckDB ─ export ─▶ web/data/*.json ─ serve(FastAPI) ─▶ SPA(web/static), /api/ask ─▶ Gemini
       └ report ─▶ Quarto(reports/quarto) ─▶ reports/output/<분기>/
```

- 단계 진입점은 `collect/`·`analyze/`의 `pipeline.py`, `backtest/runner.py`+`engine.py`, `web/cli.py`. `cli.py`는 옵션을 받아 위임만 하며 import는 함수 안에 둔다.
- SPA는 빌드 단계가 없다. `web/static/index.html`이 CDN의 React 18 UMD와 Babel standalone으로 `.jsx`를 브라우저에서 변환하고, 파일끼리는 `<script>` 로드 순서와 `Object.assign(window, {...})` 전역으로 연결된다.
- 사실 데이터는 backend exporter가 정답이고 frontend는 표시용 파생 계산만 한다. 두 계산이 어긋나면 frontend를 backend에 맞춘다.
- Gemini는 선택 기능이다. `GOOGLE_API_KEY`가 없으면 Quarto LLM 셀은 안내 문구, `/api/ask`는 503을 내고 나머지 기능은 그대로 동작해야 한다.
- `reports/quarto/_charts.py`는 Quarto 전용 plotly 차트다. `01_overview.qmd`·`04_backtest.qmd`가 같은 폴더의 `_common.py`처럼 import한다 (Phase 4 Streamlit 대시보드는 2026-10-31에 삭제).

## Invariants

어기면 에러 없이 결과만 틀어지므로, 관련 코드를 고칠 때마다 확인한다.

- **Lookahead 차단** (Spec §7.4): 전략 SQL은 `filings.filed_at <= as_of_date`로 거른다. 13F는 분기말 후 최대 45일 뒤 공개되므로 `period_of_report` 기준으로 진입하면 미래 정보를 쓰게 된다. 분기 집계 테이블(`total_scores`·`consensus_quarterly`)은 매니저 전원의 보유를 합친 값이라 그 분기 13F-HR 원본이 **모두** 제출된 뒤에만 쓴다 (`backtest/strategy.py:latest_public_period`) — 첫 제출자 기준으로 쓰면 최대 11일 앞선다. 이 판정은 DB에 들어온 제출분만 보므로, collect는 기한(`core/dates.py:sec_13f_due_at` — 기한일 미 동부 17:30) 전 분기의 제출분을 적재하지 않는다 (`check-filings`도 그 공시를 대기로 둔다). 그러지 않으면 일부만 낸 분기가 Plan 탭 목표 비중에 쓰인다. 전략별 검증은 `tests/unit/backtest/test_lookahead_guard.py`·`test_score_top_k.py` (MultiManager는 `test_multi_manager.py`).
- **정정본** (Spec §5.2): 같은 (cik, period_of_report)에서 최신 `filed_at` 1건만 `superseded_by IS NULL`이다 (`collect/loader.py:mark_supersedes`). `holdings`를 직접 읽는 SQL은 이 조건을 붙인다 — 빠뜨리면 원본과 정정본이 이중 집계된다. 추가 공개분만 담은 NEW HOLDINGS 정정은 원본을 가리지 않도록 적재하지 않는다 (`collect/pipeline.py`).
- **value 단위** (Spec §5.3): `holdings.value_usd`는 항상 달러. `filed_at < 2023-01-03` 필링은 천 달러로 보고돼 ×1000 한다 (`collect/parser.py:normalize_value`). 그 뒤에도 천 달러로 낸 필링(Baupost·Duquesne 전 분기, Himalaya 2024Q1)은 collect 마지막 단계 `collect/value_units.py`가 분기말 종가 대비 `value_usd / shares` 중앙값(< 0.01)으로 찾아 ×1000 한다.
- **holdings PK** `(accession_no, cusip, title_of_class, put_call)`: 뒤 두 컬럼은 `NOT NULL DEFAULT ''` — NULL이 들어가면 PK 중복 검사가 동작하지 않는다. 같은 PK로 분할 보고된 행은 적재 전에 합산한다 (`upsert_holdings`).
- **점수 가중치** (Spec §6.1): `config/scoring.toml [weights]` 합이 1.0(±0.01)이 아니면 `load_weights`가 예외를 낸다. 기본값 consensus 0.30, conviction 0.30, continuity 0.20, cloning_quality 0.20.
- **CUSIP → ticker** (Spec §5.1 1e): 첫 글자가 알파벳인 CINS 코드(외국 소재 미국 상장사, 예: Chubb)는 `ID_CUSIP`이 아니라 `ID_CINS`로 조회해야 찾는다. OpenFIGI 결과 중 US primary 거래소 코드(`cusip_mapper.US_PRIMARY_EXCH_CODES`)만 채택하고 `/`·`.`은 `-`로 바꾼다 (yfinance 표기). 매핑 실패는 `ticker = NULL`로 두고 전략에서 제외한다. CUSIP은 파싱할 때 대문자로 바꾼다 (`collect/parser.py`) — Akre는 KKR을 `48251w104`로 보고해, 그대로 두면 매핑이 실패하고 같은 종목이 따로 집계된다.
- **집계 전략의 종목 단위**: ConsensusTopK·ScoreTopK·NewBuyOnly·ConvictionFollow·MultiManager는 `is_etf` 종목을 빼고 발행사(CUSIP 앞 6자리)당 한 클래스만 쓴다 — 대표는 보통주이고 워런트·권리(13F 표기 `*W EXP …`, `strategy.NON_COMMON_CUSIPS_SQL`)는 뒤로 미루며, ConvictionFollow는 거장 사이에서도 합친다. 풋옵션은 보유로 세지 않는다 (`analyze/diff.py`·MultiManager·복제). 두 규칙은 순위·`LIMIT` 전에 적용한다 (`tests/unit/backtest/test_score_top_k.py`·`test_other_strategies.py`·`test_multi_manager.py`). 복제(SingleManagerClone)는 거장 보유 그대로.
- **대표 클래스 유지**: ConsensusTopK·ScoreTopK·NewBuyOnly는 한번 고른 대표 클래스를 그 클래스를 든 거장이 남아 있는 동안 바꾸지 않는다 (`strategy.ISSUER_CLASS_CANDIDATES_SQL`·`ISSUER_CLASS_ORDER_SQL`). 분기마다 `total_score`가 높은 클래스로 바꾸면 GOOG↔GOOGL처럼 같은 회사를 팔고 다시 산다. 발행사의 순위는 대표 클래스가 아니라 클래스 중 최고 `total_score`로 매긴다 — 대표 클래스 점수로 매기면 종목 선택이 달라진다.
- **자기 회사·관계사 지분**: `config/scoring.toml [affiliated_holdings]`(매니저 label → CUSIP)의 보유는 `analyze/diff.py`가 시그널에서 빼고 비중의 분모에도 넣지 않는다. 넣으면 그 매니저의 나머지 종목 conviction이 눌린다 (Ackman 2026Q3: Pershing Square Inc가 13F의 33.5%). `holdings`를 직접 읽는 MultiManager·복제와 SPA 보유 화면은 13F 그대로다.
- **오래된 13F**: 매니저별 최신 13F를 쓰는 SingleManagerClone·ConvictionFollow·MultiManager는 가장 최근에 제출된 분기보다 2분기 이상 뒤처진 13F를 쓰지 않는다 (`strategy.fresh_period_sql`·`STALE_QUARTERS`). 13F를 그만 낸 매니저(Burry, 2025Q3이 마지막)의 옛 포트폴리오가 목표에 남지 않게 — 그 매니저의 복제는 그때부터 현금이다. 한 분기 차이는 제출 시차라 그대로 쓴다.
- **평가 구간**: `backtest`는 `--start`가 없으면 첫 13F 공개일부터 돈다 (`core/db_tools.py:first_public_date`). 그 전의 현금 구간을 넣으면 전략의 연수익률만 낮아지고 SPY는 그대로라 비교가 어긋난다. 전략의 MDD·Sharpe·Calmar는 같은 run에 저장된 SPY의 값(`backtest_metrics.bench_*`)과 견주고, 수치를 인용할 때는 구간(`start`~`end`)을 함께 적는다.
- **`target_log`는 쌓기만 한다**: 그때그때 지시한 목표 비중의 기록이다 (`backtest/target_log.py`). analyze가 지난 분기 점수까지 다시 계산하고 백테스트가 지금의 규칙으로 과거를 다시 그리므로, 실제로 지시했던 목록은 여기에만 남는다. UPDATE·DELETE 하지 않고, analyze·backtest·export 어느 단계도 건드리지 않는다. `update`에 건너뛰는 옵션도 두지 않는다.
- **스키마 SSOT**: `scripts/init_db.py`. Spec §4.2의 DDL은 이와 같게 유지한다 (변경 절차는 `_claude_docs/WORKFLOWS.md`).

## Workflow Rules

- **Phase 단위 진행**: 한 Phase(또는 plan Chunk)를 마치면 멈추고 DoD(Spec §10, plan의 DoD 검증 Task) 충족 여부를 보고한 뒤 사용자 승인을 받고 다음으로 넘어간다.
- **TDD**: 실패하는 테스트 → 최소 구현 → `uv run pytest tests/unit` 전체 통과 → 커밋 (plan의 step 단위).
- **stage는 파일을 지정해서** (`git add <path>`): 루트에 커밋 대상이 아닌 미추적 파일(`handoff/`, `data/logs/`, `reports/output/`, `.omc/` 등)이 있어 `git add .`나 `-A`는 이것들을 함께 끌어들인다.
- **정적 검사**: ruff는 `src tests scripts` 전체 0건을 유지한다. mypy는 기준선이 남아 있어 수정한 파일의 위반 수가 수정 전보다 늘지 않게 한다. 기존 mypy 위반 일괄 정리는 요청받았을 때만 한다 — 무관한 diff가 섞인다.
- **`data/13f.duckdb`는 git 밖의 유일본**이다 (재수집에 수십 분 이상 + API 한도, `target_log`는 재수집으로도 되살릴 수 없다). 파일 삭제, 테이블 DROP·DELETE, 재생성 전에는 사용자에게 확인하고 복사본을 만든다. `scripts/init_db.py` 재실행은 idempotent라 여기에 해당하지 않는다. `update`는 시작할 때 `data/backups/`(Google Drive 동기화 폴더)에 최근 3개를 남긴다.
- **frontend는 `src/thirteen_f/web/static/`에서만 수정**한다. `handoff/design/`은 구현 전 디자인 원본이며, `handoff/`의 구조 권고(Next.js, "hf-data.js가 알고리즘 정답")는 실제 구현과 다르다.

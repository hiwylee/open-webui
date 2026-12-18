# Oracle 메타데이터 마이그레이션 이력 분석

## 조사 범위와 결론

Open WebUI 0.14.1의 커밋 `0990440f1`에서 `backend/open_webui/migrations/versions/`의 Python 파일 90개를 조사했다. 유일한 최종 리비전 `7d2f4b9c1e60`에서 `down_revision`을 따라가면 90개를 모두 거쳐 첫 리비전 `7e5b5dc7342b`에 도달한다. 분기나 별도 Oracle 계보는 없었다.

**Oracle에서 첫 테이블 생성만 고쳐서는 전체 이력을 실행할 수 없다.** 과거 리비전은 당시의 테이블 정의를 직접 만들며 현재 ORM의 메타데이터 이벤트가 적용되지 않는 경우가 많다. 빈 Oracle 스키마에 현재 버전의 구조를 생성하는 경로와, 과거 버전에서 사용자 데이터를 변환하는 경로를 구분해야 한다.

## 정적 조사 결과

각 파일의 최상위 `upgrade()` 본문을 Python AST로 순회했다. 아래는 해당 이름의 메서드를 직접 호출하는 파일 수다. 한 파일에서 여러 번 호출해도 1건이며 한 파일이 여러 항목에 포함될 수 있다. 호출된 별도 함수의 본문이나 `downgrade()`는 집계에서 제외했다.

| 작업                | 리비전 수 | Oracle 검토 항목                                                                    |
| ------------------- | --------: | ----------------------------------------------------------------------------------- |
| `get_bind`          |        71 | 실행 중 실제 접속과 DB 상태가 필요할 수 있다. SQL 파일 생성만으로는 검증할 수 없다. |
| `create_table`      |        42 | 문자열 길이, JSON 저장, 키 유형, 예약어                                             |
| `add_column`        |        44 | 기존 행의 기본값, NULL 허용 여부                                                    |
| `create_index`      |        35 | 조건부 인덱스, 중복 인덱스, 키 크기                                                 |
| `batch_alter_table` |        15 | 테이블 재구성 여부와 제약 조건 보존                                                 |
| `alter_column`      |         5 | 타입 변환과 기존 값 보존                                                            |
| `execute`           |        29 | 직접 SQL과 데이터 변경, 재실행 시 중복                                              |
| `drop_column`       |         8 | 삭제 전 데이터 이관                                                                 |
| `drop_table`        |         3 | 대체 테이블의 행 수와 키 대조                                                       |

별도로 파일 전체를 대소문자 구분 없이 검색했다. `sa.String()`은 9개, `sa.Text()`는 69개, 단어 경계로 시작하는 `JSON(`은 53개 파일에 있었다. `sqlite` 문자열은 12개, `postgres`는 11개, `oracle`은 0개였다. 주석과 역방향 코드도 포함한 검토 후보 수다. 90개 파일을 모두 Oracle에서 개별 실행했다는 의미는 아니다.

## 실패 지점과 변경 이력

| 리비전                                                                                                      | 관찰한 동작                                                                    | 조치 또는 확인할 위험                                                                                                                                                    |
| ----------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------ | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| [7e5b5dc7342b](../backend/open_webui/migrations/versions/7e5b5dc7342b_init.py)                              | `auth.id`와 `auth.email`에 길이가 없는 String을 쓴다.                          | 기존 Oracle Free 실행에서 `id VARCHAR2 NOT NULL`로 컴파일되어 ORA-00906으로 중단했다. 같은 파일의 `chat.share_id`는 Text에 UNIQUE를 두므로 CLOB 키 문제도 검토해야 한다. |
| [4ace53fd72c8](../backend/open_webui/migrations/versions/4ace53fd72c8_update_folder_table_datetime.py)      | 폴더 시각을 정수로 바꾸며 PostgreSQL의 epoch 변환을 지정한다.                  | 기존 데이터가 있다면 UTC 기준, 초 단위, NULL 처리까지 비교한다.                                                                                                          |
| [b10670c03dd5](../backend/open_webui/migrations/versions/b10670c03dd5_update_user_table.py)                 | SQLite 인덱스 처리와 PostgreSQL JSON 변환 경로가 다르다.                       | Oracle에서 CLOB의 JSON 인코딩 횟수와 빈 문자열 처리 결과를 대조한다.                                                                                                     |
| [3ff2c63645b8](../backend/open_webui/migrations/versions/3ff2c63645b8_reshape_config_to_per_key_rows.py)    | 단일 설정 레코드를 키별 설정으로 바꾸고 이전 테이블을 `config_old`로 보관한다. | 구형 설정을 새 테이블로 복사하지 않은 상태에서 최신 버전으로 표시하면 설정이 사라진 것처럼 보인다.                                                                       |
| [5e7a2c9d4b13](../backend/open_webui/migrations/versions/5e7a2c9d4b13_move_chat_history_to_chat_message.py) | 대화 안의 이력을 별도 메시지 행으로 옮긴다.                                    | 대화 수뿐 아니라 메시지 ID, 부모 관계, 본문과 첨부 메타데이터를 비교한다.                                                                                                |
| [e42c8f710a36](../backend/open_webui/migrations/versions/e42c8f710a36_add_notification_inbox.py)            | 동일한 세 열에 전체 인덱스와 읽지 않은 알림용 조건부 인덱스를 만든다.          | 조건이 빠지면 동일한 인덱스가 두 개가 된다. 이전 ORM 초기화 시험에서 ORA-01408을 확인했다.                                                                               |
| [7d2f4b9c1e60](../backend/open_webui/migrations/versions/7d2f4b9c1e60_add_resource_pin_table.py)            | `pinned_note`를 `resource_pin`으로 복사한 뒤 기존 테이블을 삭제한다.           | 최신 구조를 새로 만드는 것만으로 기존 고정 항목은 옮겨지지 않는다. 복사와 검증이 끝날 때까지 원본을 유지한다.                                                            |

## 기준 스키마 채택 시 판단 기준

1. **빈 스키마**에서는 해당 버전의 테이블, 인덱스와 제약 조건을 생성하고 실제 카탈로그를 대조한 뒤에만 완료로 기록한다. Oracle의 DDL은 일부가 먼저 커밋될 수 있다. 중간 실패 후 재시작 시 이미 존재하는 객체가 예상 정의와 같은지 확인한다.
2. **ORM으로 초기화한 기존 스키마**에서는 접속 사용자와 소유자를 확인한다. 테이블 개수만으로 판단하지 않고 인용 식별자, 열 이름과 폭, NULL 허용, 기본 키, 유일성, 외래 키, 인덱스를 비교한다. 추가 테이블에 구버전 데이터가 남아 있으면 별도 검증한다. 이미 적용한 변환을 중복 실행하지 않는다.
3. **과거 버전 또는 출처가 불분명한 구조**에서는 임의의 `stamp head`를 금지한다. 원본 엔진에서 지원되는 이력으로 먼저 업데이트한 사본을 만들거나, 과거 데이터 변환을 별도로 설계한다. SQLite의 `alembic_version` 행을 Oracle로 복사하지 않는다.
4. **여러 인스턴스**가 동시에 시작될 때는 마이그레이션 실행자를 하나로 제한하거나 DDL 커밋 후에도 유효한 잠금으로 직렬화한다. 설정 키 MERGE의 동시 삽입 충돌 처리만으로 DDL 동시 실행은 보호되지 않는다.
5. **후속 동기화**에서는 기준 리비전을 고정하고 새 상위 리비전과 모델 차이를 검토한다. 신규 리비전에 데이터 변환이 있는 경우 DDL이 같아도 생략해서는 안 된다. 검증되지 않은 새 head를 자동 승인하지 않는다.

## 인수 검사

깨끗한 생성, 같은 버전 재기동, 기존 데이터 보존, 열 누락이나 길이 불일치 거부를 독립적으로 시험한다. 각 경우에 처리 전후의 리비전과 소유자, 객체 수, 애플리케이션 로그인과 한글 메시지 조회 결과를 남긴다. 자동 실행의 성공은 원래 90개 리비전의 모든 데이터 변환이 Oracle에서 검증됐다는 뜻이 아니다.

## 구현한 Oracle 전용 Alembic 경로

[기동 코드](../backend/open_webui/config.py)는 `ENABLE_DB_MIGRATIONS=true`일 때 애플리케이션 URL에 따라 이력을 선택한다. Oracle은 [전용 환경](../backend/open_webui/migrations_oracle/env.py)을 통해 다음 여섯 리비전을 순서대로 적용한다. SQLite와 PostgreSQL은 기존 90개 리비전 뒤에 `b2f9a8126d37`과 `f83db73206ad`를 적용한다. 위에서 설명한 ORA-00906은 기존 경로의 실패 기록이다.

| Oracle 리비전                                                                                     | 처리                                                                                                                                                                                        |
| ------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| [owui_0001](../backend/open_webui/migrations_oracle/versions/owui_0001_tables.py)                 | 0.14.1 기준으로 고정한 테이블 DDL 60개를 실행한다.                                                                                                                                          |
| [owui_0002](../backend/open_webui/migrations_oracle/versions/owui_0002_indexes.py)                | 인덱스 DDL 87개를 실행하고 기준 구조를 검증한다. 기본 키와 유일 제약에서 자동으로 생성되는 인덱스는 이 수에 포함되지 않는다.                                                                |
| [owui_0003](../backend/open_webui/migrations_oracle/versions/owui_0003_notification_event_key.py) | 기존 알림 키의 문자 단위와 자료형을 확인하고 512자 미만이면 확장한다. 이미 확장된 컬럼은 유지한다.                                                                                          |
| [owui_0004](../backend/open_webui/migrations_oracle/versions/owui_0004_group_member_provider.py)  | 그룹 가입을 부여한 OAuth 공급자를 저장한다. 기존 가입은 출처를 판별할 수 없어 NULL로 두고 배포 전 권한을 검토한다.                                                                          |
| [owui_0005](../backend/open_webui/migrations_oracle/versions/owui_0005_group_grants.py)           | 추가 공급자를 JSON으로 보관하는 CLOB 컬럼을 추가한다. [배포 절차](oracle-metadata-development.md#oauth-and-webhook-deployment)에 따라 출처 미상 권한을 검토한다.                            |
| [owui_0006](../backend/open_webui/migrations_oracle/versions/owui_0006_null_semantics.py)         | 빈 문자열이 NULL로 저장되는 차이를 맞춘다. 제목과 이름 등 16개 컬럼의 NOT NULL을 해제하고, 채널 구성원 고유 제약과 대소문자를 구분하지 않는 이메일 고유 인덱스를 함수 기반 인덱스로 만든다. |

[실행 모듈](../backend/open_webui/internal/oracle_migrations.py)은 다음 절차로 기동한다.

1. 모델을 등록하고 실제 접속 사용자와 현재 스키마를 대조한다. SYS, SYSTEM, ADMIN으로는 실행하지 않는다. `DATABASE_SCHEMA`를 지정했다면 해당 소유자로 접속해야 한다. 애플리케이션에서 다른 소유자의 CONFIG를 읽고 쓰는 권한만으로는 마이그레이션을 실행할 수 없다.
2. 별도 물리 세션으로 `OWUI_ORACLE_LOCK` 테이블의 배타 잠금을 최대 120초 대기한다. 두 번째 세션에서 DDL을 실행하므로 DDL의 암시적 커밋 후에도 첫 세션이 잠금을 유지한다. 두 세션을 수용할 DB 접속 여유가 필요하다.
3. 전용 버전 테이블 `OWUI_ORACLE_VERSION`을 사용한다. 기존 `alembic_version`이 있으면 중단한다. 전용 버전이 없는 상태에서 `pinned_note`, `config_old`, `chatidtag`, `document` 중 하나라도 있으면 행 수와 무관하게 채택을 거부한다. 이 경우 이전 실패 이력과 데이터를 조사한 뒤 별도 소유자에 복원하는 방식을 우선 검토한다.
4. 전용 이력 없이 현재 모델 테이블이 하나라도 있으면 [카탈로그 검사](../backend/open_webui/internal/oracle_schema.py)를 먼저 수행한다. 호환되는 테이블은 보존한다. 검사 전에 잠금 테이블을 만들기 때문에 거부한 스키마에도 잠금 테이블이 남을 수 있다. 누락된 일반 인덱스만 생성하며, 고유 인덱스가 없거나 같은 이름의 인덱스가 다른 정의를 가지면 중단한다. 모델 테이블이 없으면 처음부터 생성한다. 이미 전용 이력이 있는 DB는 미적용 리비전만 실행한다. 실행 마지막에도 현재 모델과 대조한다.

검사는 열 타입·너비·NULL 허용, 기본 키와 유일 제약, 외래 키와 삭제 규칙, 필요한 인덱스의 열 순서·정렬 방향·유일성을 비교한다. 인덱스 이름이 달라도 구조가 맞으면 허용한다. 추가 테이블이나 선택 열을 모두 차단하지는 않는다. 이름이 지정된 ORM CHECK 식은 양쪽 공백을 제거한 뒤 문자열로 비교한다. 의미상 같은 식도 표기가 다르면 수동 검토가 필요하다. 기본값의 의미, JSON 본문과 과거 데이터 변환 완료 여부까지 보증하지 않으므로 별도 데이터 검사가 필요하다.

## 배포와 장애 처리

- [Oracle 설정 안내](oracle-metadata-development.md)에 따라 전용 계정과 Wallet을 준비한다. 테이블 생성 권한과 충분한 테이블스페이스 할당량, 인덱스 생성 가능 여부를 확인한다. 배포 전 복구 가능한 백업을 확보한다. `DATABASE_MIGRATION_URL`을 따로 지정하면 실제 서비스와 소유자까지 확인한다. 두 URL이 모두 Oracle이어도 같은 대상이라는 보장은 없다.
- 앱과 동일한 패키지·환경변수를 사용하는 표준 백엔드에서 실행한다. 소유자로 기동할 경우 `ENABLE_DB_MIGRATIONS=true`로 설정한다. 실행 계정과 소유자를 분리할 경우 먼저 소유자로 아래 명령을 실행하고, 검증 후 앱 계정에서는 `ENABLE_DB_MIGRATIONS=false`로 기동한다. 이때 애플리케이션 권한과 스키마 설정을 별도 검증한다.
- [Oracle CLI 설정](../backend/open_webui/alembic-oracle.ini)은 Oracle 전용 그래프를 선택한다. 아래 예제는 수동 실행과 앱 자동 기동을 구분하기 위해 해당 프로세스의 자동 실행을 끈다. 실제 DB 접속과 카탈로그 조회가 필요하므로 오프라인 `--sql`은 지원하지 않는다.

```bash
cd backend
ENABLE_DB_MIGRATIONS=false python -m alembic -c open_webui/alembic-oracle.ini upgrade head
```

소유자 세션에서 다음 결과가 한 행이고 현재 리비전이 `owui_0006`인지 확인한다. 다시 기동해 버전과 주요 데이터가 유지되는지 확인한다.

```sql
SELECT version_num FROM owui_oracle_version;
```

초기 테이블 생성이 중단된 경우에는 다시 기동하면 이어서 실행한다. 버전 테이블이 비어 있고, 남은 테이블이 고정 DDL의 앞부분과 순서·정의가 같으며, 모두 비어 있고 버전 테이블보다 나중에 생성된 경우에만 해당한다. 그 밖의 중도 실패 시 배포를 중지하고 마지막 리비전과 생성된 객체를 함께 조사한다. 같은 리비전 안에서 일부 DDL만 커밋됐을 수 있어 재실행으로 항상 복구되지는 않는다. 임의의 버전 행 삽입, 이력 테이블 제거, 자동 재생성을 피한다. 기준 리비전의 downgrade는 차단되어 있다. 깨끗한 테스트 스키마에서 재현한 뒤 백업 복원 또는 별도로 검증한 복구 절차를 적용한다.

## 다음 Oracle 리비전을 추가할 때

1. upstream을 동기화할 때 `7d2f4b9c1e60` 이후의 DDL과 데이터 변환을 대조한다. 기존 리비전의 고정 DDL을 수정하지 않는다.
2. 최종 구조는 Alembic의 `on_version_apply`에서 현재 head를 기록하는 트랜잭션 안에서 검사한다. 재기동 시에도 구조를 확인한다. 새 Oracle 리비전을 추가한 뒤에는 무버전 스키마를 우선 기존 기준 버전에서 채택하고 업데이트한다. 실행 모듈의 upstream head 검사도 검토한 뒤 갱신한다.
3. `backend`에서 `python -m alembic -c open_webui/alembic-oracle.ini revision --rev-id owui_0007 -m "describe change"`로 새 파일을 생성한다. 부모가 `owui_0006`인지 확인하고 Oracle DDL과 데이터 변환, 검증, 복구 정책을 명시한다. 기존 이력과 동일한 번호를 재사용하지 않는다.
4. 빈 설치, 기존 버전 업그레이드, 무버전 기준 구조 채택, 중도 실패, 재기동, 동시 실행을 모두 시험한다. 앱 데이터뿐 아니라 버전 행과 소유자를 확인하고 SQLite·PostgreSQL 기존 경로의 회귀 여부도 점검한다.

## 설계 근거

Oracle은 DDL 실행 시 [암시적 커밋](https://docs.oracle.com/en/database/oracle/oracle-database/26/sqlrf/COMMIT.html)을 수행한다. 마이그레이션 잠금은 별도 세션에 유지하고 인덱스 생성 중 중단되면 이미 존재하는 이름을 건너뛴 뒤 전체 구조를 검사한다. [Alembic의 on_version_apply](https://alembic.sqlalchemy.org/en/latest/api/runtime.html#alembic.runtime.environment.EnvironmentContext.configure)는 단계 적용 후 트랜잭션 완료 전에 호출된다. 검증 실패 시 최종 리비전 기록을 막을 수 있지만 이미 적용한 Oracle DDL은 별도 복구해야 한다.

## 회귀 시험

[통합 시험 스크립트](../scripts/test_oracle_migrations.py)는 컨테이너의 로컬 Oracle Free 서비스와 빈 전용 계정을 사용한다. 계정 이름은 `OWUI_TEST_`로 시작해야 하며 대상은 `127.0.0.1:1521/?service_name=FREEPDB1`이다. 테스트 환경에만 `DATABASE_URL`을 설정하고 저장소 루트에서 다음 명령을 실행한다.

```bash
python scripts/test_oracle_migrations.py
```

시험은 첫 리비전을 두 번 강제 종료한 뒤 이어서 실행되는지, 데이터가 있으면 거부하는지 확인한다. 이어서 테이블 리비전까지만 실행하고 인덱스 1개와 데이터 1행을 만든다. 두 프로세스가 동시에 업그레이드를 이어서 실행한 다음 재기동한다. 이력 행, 테스트 행, 테이블 수를 검사한다. 생성한 객체는 시험 종료 후에도 남는다. 재실행 시에는 다른 빈 계정을 쓴다.

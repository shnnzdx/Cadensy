# 05｜Backend Test Baseline Stabilization：审计、修复、两阶段结果

## 背景：架构整改期间一直被历史假失败干扰

Candidate 4/5 的 targeted tests 多数通过，但完整 `pytest -q` 先在 collection 阶段卡住，又出现 Windows/PostgreSQL `cp1252` 写入中文数据时失败。Frontend 构建另有临时 `EEXIST`/`EBUSY`，被单独登记，不混为后端产品 regression。Backend architecture re-audit 明确得出“没有值得立刻启动的 Candidate 6”，于是将重点转向恢复完整可用的 regression gate。

## 分类审计

| 已知问题 | 观察证据 | 根因分类 | 决策 |
| --- | --- | --- | --- |
| `tests/test_paths.py` 6 failed | 中文 literal 写入 Postgres 时 cp1252 error | Windows/PostgreSQL client/server encoding 或 test harness 配置 | 保留中文 fixture；修 UTF-8 DB/连接 |
| `tests/test_jobs.py` 2 failed | overdue-round job 涉及“购物” | 同一 encoding 问题 | 共享测试 harness 修复 |
| `tests/test_schema.py` 1 failed | “化疗后早上起不来”写库失败 | 同一 encoding 问题 | 保留非 ASCII schema coverage |
| `tests/test_upsert_demo_seed.py` collection | `upsert_demo_seed.py` import `DEMO_START`, `DEMO_END`，但 `seed.py` 未定义 | 代码/seed contract drift | 常量单一定义 |
| `frontend/dist/.openai/drizzle` EEXIST / `cadensy-mark.png` EBUSY | Windows generated artifact、锁/监视器、预览 sync 的 rm/cp | frontend build/tooling | 暂不动；若频繁发生再做 retry/backoff / stage-and-swap |

## Phase 1 — UTF-8 + DEMO constants（PASS，两个新失败浮现）

**实际修改：** `backend/tests/conftest.py`，`backend/app/db/seed.py`。

- Test harness 在连接前检查 `TEST_DATABASE_URL` 指向的 PostgreSQL 数据库编码；不存在则用 `TEMPLATE template0 ENCODING 'UTF8'` 创建；存在非 UTF-8 则按当时实现终止连接后重建。
- SQLAlchemy/psycopg engine 加 `client_encoding='utf8'`；核实 `server_encoding=UTF8`, `client_encoding=UTF8`。
- `seed.py` 定义 `DEMO_START` / `DEMO_END`，seed trip 的 `preferred_start_date` / `preferred_end_date` 统一复用。`upsert_demo_seed.py` 的 import 于是成立。
- 没有把中文 fixture 改 ASCII。

结果：`test_paths.py` **34 passed**（历史 6 failed 清除）；`test_jobs.py` **6 passed**（历史 2 清除）；`test_schema.py` **9 passed**（历史 1 清除）。`test_upsert_demo_seed.py` 终于收集并运行，但暴露 2 个真实代码/模型 drift：`upsert_demo_seed._ensure_trip()` 给 `Trip(...)` 传了模型没有的 `archived_at`。完整 **222 passed, 2 failed, 1 warning**。这是 Phase 1 所定义的目标已完成，并不表示 full suite 已全绿。

### Phase 1 后发现的 destructive safety 风险

自动检测 DB 编码并进行 terminate/drop/recreate 是高风险行为：如果 `TEST_DATABASE_URL` 误配为普通开发 DB，就可能破坏数据。必须先要求 test-only DB 命名；安全 guard 不是依靠 “一般不会配错” 的约定。明确不得操作生产 DB，`.env` 中实际密码不进入档案。

## Phase 2 — stale seed contract + destructive guard（PASS）

**实际修改：**

- `backend/app/db/upsert_demo_seed.py`
- `backend/app/db/upsert_demo_login.py`
- `backend/tests/conftest.py`
- `backend/tests/_db_test_harness.py`
- `backend/tests/test_db_safety.py`

**修复 1：旧模型字段**：`upsert_demo_seed._ensure_trip()` 移除 `Trip(archived_at=None)` 和旧更新赋值；保留 demo trip 的日期、状态、人数、幂等 upsert。相同过时的 `archived_at` 参数及旧 `ALTER TABLE trip ADD COLUMN ... archived_at` 从 `upsert_demo_login.py` 移除，不为了满足 stale seed code 把字段硬加回 ORM。

**修复 2：测试 DB 重建安全性**：把 test-only 命名校验的纯函数移入 `_db_test_harness.py`，在 destructive test setup 前拒绝非测试名称。明确接受的形式如 `tripsync_test`, `test_*`, `*_test`, `pytest_*`, `*_pytest`；`tripsync`, `cadensy_prod` 不允许。合法测试 DB 从管理库侧重建干净的 UTF-8 disposable DB，然后 `create_all()`，避免 Windows/Postgres 上脆弱的 `drop_all()` 路径。`test_db_safety.py` 检查命名规则、拒绝普通 DB 和 shell `TEST_DATABASE_URL` 覆盖优先级；其中还包含 demo destructive seed 对非本地 DB 的限制测试。

### Phase 2 最终数字

```text
pytest tests/test_upsert_demo_seed.py -q
→ 2 passed

pytest tests/test_db_safety.py tests/test_schema.py tests/test_paths.py tests/test_jobs.py -q
→ 58 passed

pytest -q
→ 230 passed, 1 warning
```

之前 6+2+1 的 Unicode 数据写入失败不再出现；完整 pytest 不再因 DEMO import 被阻断；两个 `upsert_demo_seed` 运行期失败也修复。该结果来自用户/Codex 提供的本地测试输出，归档者没有在 GitHub 上重跑。

## 仍应记住的安全注意

- 名称带 `_test` **不是绝对防误删证明**；实际环境应使用专门 disposable `TEST_DATABASE_URL`、最小权限凭据，严禁指向生产/共享数据。
- 重建库是 destructive；只可在明确允许的本地/CI disposable 环境进行。
- 不保存数据库凭据、`.env` 文件正文或可用于操作生产服务的连接串。
- Windows/frontend preview artifacts 的偶发锁异常属于**未解决或无需目前解决**的独立 tooling debt，后续只有高频出现才考虑对 `frontend/scripts/sync-trip-preview.mjs` 的删除/复制增加窄 retry/backoff；更重的 stage-and-swap 仅在必要时考虑。

## 产生的工程收益

以前 `pytest -q` 失败未必是代码 regression；现在 repo-wide backend suite 可以在当前本地受控测试数据库上作为实用的 regression gate。它提升将来 AI 代理、多人协作与后端功能开发的反馈质量，而不是改变产品 feature 本身。

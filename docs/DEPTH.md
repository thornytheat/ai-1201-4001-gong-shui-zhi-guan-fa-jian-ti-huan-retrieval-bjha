# 业务模块与运行边界

## 功能模块

| 模块 | 业务模块 | 功能 | 核心代码 | 单元测试 |
|---|---|---|---|---|
| M1 | plate_alias | 解析请求、约束与可检索词 | `src/valvebench/plate_alias/interpretation.py` | `tests/test_plate_alias.py` |
| M2 | water_catalog | 按发布时钟选择当前版本 | `src/valvebench/water_catalog/selection.py` | `tests/test_water_catalog.py` |
| M3 | valve_terms | 编制候选与来源证据 | `src/valvebench/valve_terms/ranking_signals.py` | `tests/test_valve_terms.py` |
| M4 | coupling_gate | 过滤不符合执行约束的记录 | `src/valvebench/coupling_gate/restrictions.py` | `tests/test_coupling_gate.py` |
| M5 | pressure_order | 择优与明确降级 | `src/valvebench/pressure_order/ordering.py` | `tests/test_pressure_order.py` |
| M6 | depot_issue | 产出操作回执并汇总 | `src/valvebench/depot_issue/outcome.py` | `tests/test_depot_issue.py` |

## 退化边界

| 边界 | 输入 | 风险 | 处理 | 代码位置 | 测试 |
|---|---|---|---|---|---|
| TRAP-45 | 组合字符、全角符号与 Emoji 混排 | 重写前后无法定位原文 | 保留原文 Unicode 区间 | `src/valvebench/plate_alias/service.py` | `tests/test_plate_alias.py::TestRequest::test_unicode_offsets` |
| TRAP-42 | 未来记录已到达但还未生效 | 提前参与结果 | 在读视图和候选来源按事件时间裁剪 | `src/valvebench/water_catalog/selection.py` | `tests/test_water_catalog.py::TestEdition::test_future_record_is_absent_at_query_time` |
| TRAP-26 | 旧游标与新游标竞争发布 | 覆盖当班变更 | 事务内对比游标并拒绝旧写入 | `src/valvebench/water_catalog/service.py` | `tests/test_water_catalog.py::TestEdition::test_stale_publication_is_rejected` |
| TRAP-54 | 规则或档案切换后复用旧检索结果 | 用旧来源生成新回执 | 当前来源摘要与可见列表共同标识，发布和回滚重算 | `src/valvebench/water_catalog/selection.py` | `tests/test_water_catalog.py::TestEdition::test_version_replay_restores_old_index` |
| TRAP-43 | 召回源空集 | 除零或误发一个兜底条目 | 明确零覆盖与空召回 | `src/valvebench/valve_terms/service.py` | `tests/test_valve_terms.py::TestCandidate::test_empty_corpus_remains_defined` |
| TRAP-23 | 临时限制结束时刻 | 相邻窗口被重复禁用 | 使用半开窗口 | `src/valvebench/coupling_gate/contracts.py` | `tests/test_coupling_gate.py::TestGate::test_half_open_control_window` |
| TRAP-19 | 全局和单记录限制同时命中 | 规则顺序改变处理结果 | 统一按阶段过滤并对结果归因 | `src/valvebench/coupling_gate/service.py` | `tests/test_coupling_gate.py::TestGate::test_overlapping_rules_are_order_independent` |
| TRAP-53 | 长短和空查询混合批请求 | 候选统计相互影响 | 独立计算候选和排序证据 | `src/valvebench/depot_issue/service.py` | `tests/test_depot_issue.py::TestWorkflow::test_online_and_separate_batch_agree` |
| TRAP-61 | 一张变更单混有抢修停用与残缺简称新件 | 整单退回拖慢同单抢修件，或照发导致检索不到替换件 | 逐条裁决，健康变更生效、残缺简称隔离进 `change_quarantine`，发布仍推进 | `src/valvebench/water_catalog/selection.py` | `tests/test_change_quarantine.py::TestChangeIsolation::test_missing_abbreviation_is_isolated_while_siblings_go_live` |
| TRAP-62 | 停用单指向目录中不存在的阀件 | 错填停用被静默吞掉，台账无法对账 | 隔离为 `unknown-withdraw-target`，保留原事件且不推进该键时钟 | `src/valvebench/water_catalog/selection.py` | `tests/test_change_quarantine.py::TestChangeIsolation::test_withdraw_of_unknown_entry_is_quarantined_not_silently_accepted` |
| TRAP-63 | 误删阀件后重发或回滚 | 在库数量与按原简称检索的索引只恢复其一 | upsert 重发与回滚都重建 `postings` 索引并带回 `on_hand`，两项一并恢复 | `src/valvebench/water_catalog/selection.py` | `tests/test_change_quarantine.py::TestChangeIsolation::test_resend_restores_stock_and_label_retrieval` |
| TRAP-64 | 旧变更记录晚到（含重复事件） | 旧状态覆盖已生效的新状态 | 每键事件时钟比较，旧事件隔离为 `stale-change` 且不写入 | `src/valvebench/water_catalog/selection.py` | `tests/test_change_quarantine.py::TestChangeIsolation::test_late_change_cannot_overwrite_newer_state` |

运营员可使用 inspect 查看切换前后的诊断。人工处理、禁售和权限缺失由服务使用同一套查询链路产生。

## 变更级隔离台账

发布时 `changes` 中的每一条事件独立裁决，互不连坐。无法生效的事件进入版本数据中的
`change_quarantine`，每条包含：

| 字段 | 含义 |
|---|---|
| `id` | 原条目 id（畸形事件也尽力提取，用于对账） |
| `action` | 原始 `upsert` / `withdraw` 动作 |
| `reason` | 稳定原因码，见下 |
| `detail` | 人类可读说明 |
| `recoverable` | 是否可经更正重发恢复（迟到/重复事件为 `false`） |
| `event` | 原始事件 payload，逐字保留 |

原因码：`malformed-change`（结构不合法）、`unsearchable-abbreviation`（label 无可检索词）、
`unknown-withdraw-target`（停用目标不存在）、`stale-change`（事件时钟不新于当前状态）。
被隔离事件不推进该键的事件时钟，因此更正后可凭更晚时钟重发。全量 `records` 替换会重置台账；
回滚恢复历史快照时，台账随该版本一并还原。发布回执的 `quarantined` 字段同时给出档案级
（`reasons`/`total`）与变更级（`change_reasons`/`quarantined_changes`）两组计数。

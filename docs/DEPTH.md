# 共租储藏间条款问答的模块与故障回归

- 领域：AI/ML - 搜索与推荐
- 共租储藏间客服根据租户追问的换锁、过户与潮损条款生成仅引用生效且可见条款的续问答复。

## 功能模块

| 模块 | 操作 | 入口 | 核心文件 | 测试 |
| --- | --- | --- | --- | --- |
| M1 lease_editions | 增量登记、发布、回滚并记录当前激活代际 | `POST /releases` | `src/cellarnote/lease_editions/contracts.py`  `src/cellarnote/lease_editions/service.py` | `tests/test_lease_editions.py` |
| M2 clause_passages | 对疑问承接词展开上文检索词，按局部证据分检索句段 | `POST /answer-lease` | `src/cellarnote/clause_passages/contracts.py` `src/cellarnote/clause_passages/extract.py` `src/cellarnote/clause_passages/service.py` | `tests/test_clause_passages.py` |
| M3 clause_proof | 按单调折线校准证明强度，将低样本量信号回缩至基准 | `POST /answer-lease` | `src/cellarnote/clause_proof/contracts.py` `src/cellarnote/clause_proof/calibration.py` `src/cellarnote/clause_proof/service.py` | `tests/test_clause_proof.py` |
| M4 tenant_access | 先验证区域、角色和所有者，再执行规则窗口内拒绝优先的裁决 | `POST /answer-lease` | `src/cellarnote/tenant_access/contracts.py` `src/cellarnote/tenant_access/audience.py` `src/cellarnote/tenant_access/service.py` | `tests/test_tenant_access.py` |
| M5 tenant_citations | 从现行可见句段提取原文，保留修订号、字符跨度与引用摘要；长答复凭续答凭据分段，预算与单篇上限按整轮累计 | `POST /answer-lease` | `src/cellarnote/tenant_citations/contracts.py` `src/cellarnote/tenant_citations/quotes.py` `src/cellarnote/tenant_citations/continuation.py` `src/cellarnote/tenant_citations/service.py` | `tests/test_tenant_citations.py` `tests/test_continuation.py` |
| M6 answer_history | 记录决定与后续结果，按窗口查阅去重后的观测 | `GET /activity` | `src/cellarnote/answer_history/contracts.py`  `src/cellarnote/answer_history/service.py` | `tests/test_answer_history.py` |
| M7 clause_dependencies | 核对条款与链接修订、适用主题和引用权限 | `POST /answer-lease` | `src/cellarnote/clause_dependencies/contracts.py` `src/cellarnote/clause_dependencies/clause_dependencies_rules.py` | `tests/test_clause_dependencies.py` |

## 边界回归

| 编号 | 故障 | 处理位置 | 测试 |
| --- | --- | --- | --- |
| TRAP-23 | 闭区间会重复纳入已经到期的记录 | `src/cellarnote/tenant_access/service.py` | `tests/test_tenant_access.py::TestVisibility::test_explicit_end_is_exclusive` |
| TRAP-26 | 陈旧激活代际覆盖新变动 | `src/cellarnote/lease_editions/service.py` | `tests/test_lease_editions.py::TestCatalog::test_adjacent_versions_compare_epoch` |
| TRAP-41 | 进程重启不能丢失已发布代际 | `src/cellarnote/lease_editions/service.py` | `tests/test_lease_editions.py::TestCatalog::test_commit_and_restart` |
| TRAP-43 | 空查询无候选也有确定结果 | `src/cellarnote/clause_passages/service.py` | `tests/test_clause_passages.py::TestRetrieval::test_empty_request_distinct_from_dirty_row` |
| TRAP-44 | 高分证明样本必须经过折线校准及来源约束 | `src/cellarnote/clause_proof/service.py` | `tests/test_clause_proof.py::TestSignal::test_calibration_references_interpolation` |
| TRAP-45 | 中文引文段落保留原文字符边界 | `src/cellarnote/clause_passages/service.py` | `tests/test_clause_passages.py::TestRetrieval::test_excerpt_has_original_offsets` |
| TRAP-53 | 加入其他候选不改变已存在候选的信号 | `src/cellarnote/clause_proof/service.py` | `tests/test_clause_proof.py::TestSignal::test_candidate_invariance_in_mixed_batch` |
| TRAP-54 | 修改字典后下游不复用上一份索引 | `src/cellarnote/clause_passages/service.py` | `tests/test_clause_passages.py::TestRetrieval::test_upstream_dictionary_replacement` |
| TRAP-61 | 续答分段合并不漏条、不重复原文，预算按整轮累计截断 | `src/cellarnote/tenant_citations/quotes.py` | `tests/test_continuation.py::ContinuationRoundTrip::test_segments_together_cover_every_item_once` |
| TRAP-62 | 续发前发布、停办或回滚推进代际，旧凭据整轮作废而非拼接新旧版本 | `src/cellarnote/tenant_citations/continuation.py` | `tests/test_continuation.py::ContinuationGenerationChange::test_publish_voids_the_whole_round` |

发布安装同一个版本的索引、信号、限制与排序策略。服务以一次读取获得内容和实时限制，每张回执记录使用的版本与激活代际。

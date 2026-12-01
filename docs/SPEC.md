# 共租储藏间条款问答接口契约

## 请求与状态

`at`、`starts`、`ends` 使用同一时钟的整数秒，区间包含开始、不包含结束。`region` 与 `roles` 由运营入口提供。`actor` 表示业务主体，`request_id` 是一次决定的幂等键，在同一个激活代际内必须绑定相同请求体。

`records[]` 是登记的完整修订，含 `key`、`revision`、`title`、`body`、有效区间、敏感角色、展示分组、标签、分面和业务属性。删除写入 `remove[]`，元素只需业务键和新修订号。发版、回滚和实时冻结均比较 `expected_epoch`。固定 `version` 标识内容版本，`epoch` 则在激活内容版本或实时冻结变化时前进。

## 决策

- 先验证区域、角色和所有者，再执行规则窗口内拒绝优先的裁决。
- 对疑问承接词展开上文检索词，按局部证据分检索句段。
- 按单调折线校准证明强度，将低样本量信号回缩至基准。在线得分是候选相关性与信号权重之积。`signals.origins` 声明各信号来源及退化原因计数。
- 核对条款与链接修订、适用主题和引用权限。通过的条目在 `operator_check` 证据中附带该场景的计算结果。
- 从现行可见句段提取原文，保留修订号、字符跨度与引用摘要。候选分数必须有限，`selection_metrics` 来自当前可见集合及最终展示条目。

## 返回状态

- `ready` 返回可执行的条目，`no_match` 返回空列表和解释字段。
- 发布回执中的 `rejected` 标识未进入状态的坏行，歧义变更与陈旧输入分别返回 422 与 409。
- 不可见的条目由后台在召回前排除。实时冻结在回滚时继续生效。已提交的决定可以通过原来相同条件重试，当前登记代际变化后使用新状态重新求值。

## 续答分段

长答复在客服窗口中一次只放得下一段。首轮 `POST /answer-lease` 按 `limit`（不超过策略 `request_cap`）返回一段；整轮仍有条目时，响应附带 `continuation` 续答凭据，整轮结束时为 `null`。续发请求原样携带首轮检索条件并附 `cursor`，`request_id` 可换用新的幂等键（凭据签名不绑定 `request_id`），服务据此返回下一段。

- 凭据为 `vc1.<base64url 载荷>.<指纹>`，绑定原问题签名以及签发时的 `epoch`、`version`、`digest` 和下一段偏移；损坏或被篡改返回 422 `INVALID_CONTINUATION`，与原问题不一致返回 422 `CONTINUATION_REQUEST_MISMATCH`。
- 各段由同一份快照确定性重算后按偏移切片：规范序中的每条通过校验的条款恰好出现一段，跨段引文摘要去重，合起来不漏条、不重复同一条原文，且所有引文携带同一 `version`。
- 续发前条款库发生发布、停办（实时冻结）或回滚，`epoch`/`version`/`digest` 任一变化即判定旧版结果失效：返回 409 `CONTINUATION_VOIDED_REASK`，整轮作废，不得把新旧两版拼入同一段，也不得补发已失效条文；调用方须以原问题重新提问开启新轮。
- `character_budget` 字数预算与 `per_document` 单篇引文上限按整轮累计，不按段重置；预算不足的引文不再提取，条目截断并计入 `omitted_support`（如 `REMAINING_BUDGET_LIMIT`），`unused_characters` 表示截至本段的整轮剩余预算。
- 策略 `selection.pageable` 为 `false` 时不签发凭据，携带 `cursor` 的请求返回 422 `PAGING_UNSUPPORTED`；缺省开启分段。

## 本地样本

`register.json` 初始化在班记录以及策略，`request.json` 重放租户追问的换锁、过户与潮损条款，`late_changes.json` 同时携带修订、撤回和期限上下界颠倒的坏行。`hold.json` 适合交接时临时冻结备用项。

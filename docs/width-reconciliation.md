# 跨班组宽度归一与开馆清单一致性

新老班组巡同一批通道：新单按厘米（`width_cm`），旧量尺把两米多记成二十多
（原始读数 `21` 表示约 `210cm`，即旧尺记法乘以 10）。旧巡检单没写量尺时，
一个“几十”既可能是旧尺的两米多宽厅，也可能是真窄道的几十厘米。本模块把所有
原始读数归一到唯一的厘米宽度，再让**开馆清单**与**公共问路**共用同一条
`passages.reason` 资格规则，保证同一物理宽度给出同一套可走入口。

## 主管裁定口径

旧单按哪种口径补齐，是值班主管（admin）的显式决定，决定持久化并保留历史：

```sh
python3 -m app call register-width-crew --role operator --body \
  '{"crew":"CREW-NEW","label":"新班组","convention":"cm","at":2015000900}'
python3 -m app call register-width-crew --role operator --body \
  '{"crew":"CREW-OLD","label":"老班组","convention":"old_tape","at":2015000900}'
python3 -m app call set-width-policy --role admin --body \
  '{"policy":"crew","at":2015000950,"reason":"值班主管裁定按班组口径补齐"}'
python3 -m app call width-policy --role viewer
```

两种口径（`domain/widths.py`）：

- `crew`（班组口径）：记录显式单位优先；未写量尺的记录按所属班组登记的
  约定换算（老班组 `old_tape` ×10，新班组 `cm` ×1）。班组未登记约定的
  无单位旧单会被拒绝（`width_ambiguous`），不会静默猜测。
- `range`（读数范围）：先在同批次内收集同一通道的显式厘米读数作为锚点，
  在 ×1/×10 两个尺度中选与锚点最接近的；没有锚点时按校准区间判定——
  裸“几十”（10–99）属于旧尺记法带（锚点：两米多 ↔ 二十多），×10；
  其余按厘米。

显式 `unit` 支持 `cm/厘米/公分` 与 `old_tape/dm/分米/旧尺/老尺` 等别名。
归一结果超出馆区物理宽度带 `[20,1200]cm` 的记录整批回滚并指明记录号。

## 批次录入与幂等

```sh
python3 -m app call ingest-width-batch --role operator --request-key BATCH-1 \
  --body "$(cat examples/width_batch.example.json)"
```

请求体为 `{"batch":"BATCH-001","campus":"ROOK-ANNEX","at":..., "records":[...]}`
（也可直接把 JSON 作为 `--body` 内联传入），每条记录支持
`record_id/passage/crew/unit/raw_width/at/note`（也接受
`id/通道/班组/量尺/reading` 等别名）。仓库附 `examples/width_batch.example.json`
作为可直接修改的样例。

- 原始单全部进入 `width_observations`  append-only 台账，保留原始值、
  尺度因子、归一值与判定依据（`explicit_unit/crew/range_anchor/range_band`）。
- 每个通道取批次内**最新观测**作为规范宽度，写回 `passageways.width_cm`
  并递增 `revision`、追加 `constraint_events`；因此 `passage-catalogue`、
  `entrance-sets` 与 `find-passage` 自动使用同一宽度事实。
- 同一 `batch` 重跑或重试：批次摘要一致时直接返回首次回执（`reused:true`），
  不新增任何观测/入口记录；同一批次号换不同记录返回 409 `batch_conflict`。
  HTTP 层的 `Idempotency-Key` 还会重放完整回执，键复用但 body 不同返回 409。

## 开馆清单：草稿与签发快照

```sh
python3 -m app call entrance-sets --role viewer --body \
  '{"campus":"ROOK-ANNEX","at":2015001000}'
python3 -m app call prepare-opening-checklist --role operator --body \
  '{"checklist":"CL-OPENING","campus":"ROOK-ANNEX","at":2015001000,"batch":"BATCH-001"}'
python3 -m app call sign-opening-checklist --role admin --body \
  '{"checklist":"CL-OPENING","at":2015001005}'
python3 -m app call opening-checklist --role viewer --body '{"checklist":"CL-OPENING"}'
python3 -m app call opening-consistency --role operator --body \
  '{"checklist":"CL-OPENING","at":2015002000}'
```

- `prepare` 用 `compute_entries`（即 `passages.reason`）对全部通道×三个
  访问分群（`standard/wide/step_free`）生成 `opening_entries`，主键
  `(checklist,passage,access)`，重复准备只 upsert，不产生重复入口行。
- `sign`（仅 admin/值班主管）把草稿入口集连同每条的 `eligible/blocked_by/
  width_cm/revision` 快照写入并计算 digest，清单转为 `signed`。
- **已签清单永久保留签发时那套入口**：之后到达的巡检只更新活的登记与
  公共问路，`opening-checklist` 始终返回冻结行；对同一已签 key 再次
  `prepare` 返回 409 `checklist_frozen`，需要新版清单时使用新的
  `checklist` key（如 `CL-OPENING-V2`）重新准备、签发。
- `opening-consistency` 用指定时刻的活登记与冻结快照逐行比对，报告
  digest 是否完好、哪些入口新增/移除或宽度变化；`digest_intact` 恒为真。

## 公共问路批量核对

`wayfinding-batch` 在同一连接上对一批查询逐条调用真实的 `publishing.search`
（同一 ranker、同一 guard、同一宽度规则），用于开馆前一次性核对：

```sh
python3 -m app call wayfinding-batch --role viewer --body \
  '{"campus":"ROOK-ANNEX","at":2015001000,"queries":[{"query":"OLH","access":"wide"}]}'
```

## 500 巡检 / 5000 问路 / 10 秒验收

一条命令在一次性临时库上生成确定性的 60 条通道（含 10 条“二十多→两米多”
旧尺宽厅、12 条真窄道、8 条台阶窄道与 30 条展廊）、恰好 500 条巡检单与
5000 次问路，走完主管裁定→批次录入→清单准备/签发→晚到记录→重跑幂等→
批量问路计时的全流程，并输出每个不变量与耗时：

```sh
python3 -m app opening-check                 # crew 口径，临时库
python3 -m app opening-check --policy range  # 读数范围口径
python3 -m app opening-check --database /tmp/opening.sqlite3  # 保留现场（新文件）
```

当前环境实测（Python 3.11，标准库 SQLite）：`ingest 500` 约 0.005–0.007s、
`query 5000` 约 1.1–1.6s，`check_total` 约 1.2–1.6s；冷进程
`python3 -m app opening-check` 端到端墙钟约 1.7s，远低于 10 秒门槛。
报告 `"ok": true` 表示全部不变量成立
（旧尺宽厅在 wide/step_free 均可走、真窄道仍被拦截、草稿与活入口集一致、
5000 次查询无合格目标被藏掉、签发后晚到不改写快照、重跑零新增行）。
对应回归测试见 `tests/test_width_reconcile.py`，其中包含同样规模的
<10 秒契约测试。

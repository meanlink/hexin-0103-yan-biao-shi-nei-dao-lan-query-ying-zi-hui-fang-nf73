# 展区导览值班流程

1. 巡查录入 `RAMP` 宽 190cm，有升降辅助；`STEPS` 宽 75cm，存在台阶。
2. 针对普通、轮椅宽度、无台阶三个分群录入不同的真实查询和正负通道。在标签有效期间签版。
3. 录入当前部署 `SEARCH-BASE` 和两个备选 ranker。观察相同查询时用唯一追踪键记录当前和候选两侧。
4. 归一化后不匹配标注的输入依旧计入脏记录，回放不将其当作已校准查询。
5. 回放得到分群的配对倒数排名比较。候选若把不可达或明确规避的通道放第一，禁止发布。
6. 审批通过的报告只有一天有效。主管重查采样、水位、标注摘要和巡检版本，切换当前路线首版。
7. 观众再次搜索时得到新版本结果和确切通道检查修订号。布展期间关闭通道，已有审批不会覆盖在线通道检查。

```sh
python3 -m app call find-passage --body '{"campus":"ROOK-ANNEX","query":"east gallery","access":"step_free","at":2015000000}'
python3 -m app commands --role operator
```

业务时间采用 UTC 整数秒。独立的 `demo` 使用固定时钟与合成馆区。

## 开馆前跨班组宽度核对

1. 值班主管先裁定旧单补齐口径：`set-width-policy` 选 `crew`（按班组登记的
   量尺约定）或 `range`（按读数范围与同通道厘米锚点推断）；班组量尺约定由
   operator 用 `register-width-crew` 登记。
2. 用 `ingest-width-batch` 录入整批巡检单（`batch` 为自然幂等键，可安全
   重跑/重试）；归一后的厘米宽度写回通道登记，旧尺“二十多”还原为两百多厘米。
3. 用 `entrance-sets` 与 `wayfinding-batch` 核对清单和公共问路的可走入口
   必须一致；`prepare-opening-checklist` 生成草稿，`sign-opening-checklist`
   由 admin 签发并冻结入口集。
4. 签发后晚到的巡检只更新活登记与问路；已签清单保持签发时那套入口，
   `opening-consistency` 可查看差异；需要更新清单时换一个新的 checklist key。
5. 开馆前用 `python3 -m app opening-check` 跑 500 条巡检与 5000 次问路的
   端到端验收，`check_total` 应在 10 秒内且报告 `ok:true`。细节见
   [width-reconciliation.md](width-reconciliation.md)。

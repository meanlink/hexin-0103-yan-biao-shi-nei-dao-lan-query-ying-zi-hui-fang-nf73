# 沿标

鹭塔博物馆在临展上线前会切换公共通道搜索的权重。通道遮挡、近期量测与无阶路线变更容易让总体排名指标掩盖错误。沿标使用标注集、当前配对流量与独立检查门槛，并在审批后切换实际检索版本。

```sh
python3 -m app demo
python3 -m unittest -q
python3 -m app seed
docker compose up -d --build --wait
```

跨班组宽度归一与开馆清单：新单按厘米、旧量尺“二十多”按 ×10 还原为两米多；
值班主管用 `set-width-policy` 裁定按班组口径（`crew`）或读数范围（`range`）
补齐。500 条巡检批次幂等录入后，开馆清单与公共问路共用同一宽度资格规则；
清单签发即冻结入口集，晚到巡检不改写，同批重跑不新增入口记录。
一条命令跑完 500 巡检 + 5000 问路的开馆前验收（含 <10 秒计时与全部不变量）：

```sh
python3 -m app opening-check            # 默认 crew 口径、一次性临时库
python3 -m app opening-check --policy range
```

详见 [跨班组宽度归一与开馆清单](docs/width-reconciliation.md)。

Python 3.11.2 标准库、SQLite WAL、结构化 CLI 和 JSON HTTP。默认入口为 `127.0.0.1:18912`。查看路线用 `viewer / viewer-demo`，登记巡检和回放用 `operator / operator-demo`，签发标签及发布 ranker 用 `admin / admin-demo`。详情见 [值班流程](docs/access-release.md)。

源代码的 `domain/` 划分为通道检查、标注、影子采样、差异计算、发布路由。镜像由标准库 API、转发、后台检查、存储快照和审计组成。测试可由标准库 unittest 发现。代码按 MIT 许可发布。

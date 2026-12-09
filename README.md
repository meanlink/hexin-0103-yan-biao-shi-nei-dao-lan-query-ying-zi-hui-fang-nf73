# 沿标

鹭塔博物馆在临展上线前会切换公共通道搜索的权重。通道遮挡、近期量测与无阶路线变更容易让总体排名指标掩盖错误。沿标使用标注集、当前配对流量与独立检查门槛，并在审批后切换实际检索版本。

```sh
python3 -m app demo
python3 -m unittest -q
python3 -m app seed
docker compose up -d --build --wait
```

Python 3.11.2 标准库、SQLite WAL、结构化 CLI 和 JSON HTTP。默认入口为 `127.0.0.1:18912`。查看路线用 `viewer / viewer-demo`，登记巡检和回放用 `operator / operator-demo`，签发标签及发布 ranker 用 `admin / admin-demo`。详情见 [值班流程](docs/access-release.md)。

源代码的 `domain/` 划分为通道检查、标注、影子采样、差异计算、发布路由。镜像由标准库 API、转发、后台检查、存储快照和审计组成。测试可由标准库 unittest 发现。代码按 MIT 许可发布。

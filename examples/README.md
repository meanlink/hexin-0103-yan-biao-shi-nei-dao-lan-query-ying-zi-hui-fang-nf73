# 示例：跨班组宽度批次

先准备一个带种子馆区的库，并登记两个班组、由 admin 裁定补齐口径：

```sh
python3 -m app --database ./data/example.sqlite3 seed
python3 -m app --database ./data/example.sqlite3 call register-width-crew --role operator \
  --body '{"crew":"CREW-NEW","label":"新班组","convention":"cm","at":2015000900}'
python3 -m app --database ./data/example.sqlite3 call register-width-crew --role operator \
  --body '{"crew":"CREW-OLD","label":"老班组","convention":"old_tape","at":2015000900}'
python3 -m app --database ./data/example.sqlite3 call set-width-policy --role admin \
  --body '{"policy":"crew","at":2015000950,"reason":"值班主管裁定按班组口径补齐"}'
```

然后录入本目录的示例批次（重跑同一命令返回 `reused:true`，不会新增记录）：

```sh
python3 -m app --database ./data/example.sqlite3 call ingest-width-batch --role operator \
  --body "$(cat examples/width_batch.example.json)"
```

核对同一物理宽度在清单与公共问路中的入口集合：

```sh
python3 -m app --database ./data/example.sqlite3 call entrance-sets --role viewer \
  --body '{"campus":"ROOK-ANNEX","at":2015001000}'
python3 -m app --database ./data/example.sqlite3 call prepare-opening-checklist --role operator \
  --body '{"checklist":"CL-EXAMPLE","campus":"ROOK-ANNEX","at":2015001000,"batch":"BATCH-EXAMPLE-001"}'
python3 -m app --database ./data/example.sqlite3 call sign-opening-checklist --role admin \
  --body '{"checklist":"CL-EXAMPLE","at":2015001005}'
```

完整的 500 巡检 / 5000 问路规模验收无需准备数据：

```sh
python3 -m app opening-check
```

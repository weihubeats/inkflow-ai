>大家好，这里是**小奏**,觉得文章不错可以关注公众号**小奏技术**


## 传统肉眼`EXPLAIN ANALYZE`有多折磨

之前面对慢SQL，我们一般都是使用 `EXPLAIN ANALYZE`命令，

比如PG我们`EXPLAIN`一下
```SQL
EXPLAIN  SELECT o.order_id,
       o.user_id,
       o.order_status,
       o.order_amount,
       i.item_id,
       i.product_name,
       i.item_price,
       i.item_quantity
FROM orders o
         JOIN order_items i ON o.order_id = i.order_id
WHERE o.user_id = 8888
  AND o.create_time >= NOW() - INTERVAL '3 months';
```


```
Gather  (cost=3992.04..19565.50 rows=30 width=52)
  Workers Planned: 2
  ->  Hash Join  (cost=2992.04..18562.50 rows=12 width=52)
        Hash Cond: (i.order_id = o.order_id)
        ->  Parallel Seq Scan on order_items i  (cost=0.00..14476.67 rows=416667 width=36)
        ->  Hash  (cost=2992.00..2992.00 rows=3 width=24)
              ->  Seq Scan on orders o  (cost=0.00..2992.00 rows=3 width=24)
                    Filter: ((user_id = 8888) AND (create_time >= (now() - '3 mons'::interval)))

```

可以看到 缩进混乱、箭头迷离，光是找 **“到底哪一步慢”** 就要花半天

**拒绝反人类。** 今天推荐一个 Datadog 低调推出的**免费**工具，能把那堆天书瞬间变成清晰的**火焰图**。


------------------------

## 它是什么

**Datadog Explain Plan Visualizer** 一个 Web 版的数据库执行计划可视化工具，**无需登录，完全免费**。

👉 **核心能力对比**：

| 维度 | ❌ 传统命令行         | ✅ Datadog Visualizer          |
| ---- | -------------------- | ----------------------------- |
| 视觉 | 纯文本，密恐患者噩梦 | 火焰图 + 拓扑树，逻辑秒懂     |
| 定位 | 人工计算 Cost/Time   | 红色高亮，自动标注瓶颈节点    |
| 深度 | 容易忽略 I/O 细节    | 深度整合Buffers (I/O)消耗分析 |

## 实战

比如刚才上面的SQL，我们先将执行计划查询成JSON

```sql
EXPLAIN (ANALYZE, FORMAT JSON, VERBOSE, BUFFERS)
SELECT o.order_id,
       o.user_id,
       o.order_status,
       o.order_amount,
       i.item_id,
       i.product_name,
       i.item_price,
       i.item_quantity
FROM orders o
         JOIN order_items i ON o.order_id = i.order_id
WHERE o.user_id = 8888
  AND o.create_time >= NOW() - INTERVAL '3 months';
```

执行SQL输出如下json
```json
[
  {
    "Plan": {
      "Node Type": "Gather",
      "Parallel Aware": false,
      "Async Capable": false,
      "Startup Cost": 3992.04,
      "Total Cost": 19565.50,
      "Plan Rows": 30,
      "Plan Width": 52,
      "Actual Startup Time": 193.475,
      "Actual Total Time": 460.375,
      "Actual Rows": 5,
      "Actual Loops": 1,
      "Output": ["o.order_id", "o.user_id", "o.order_status", "o.order_amount", "i.item_id", "i.product_name", "i.item_price", "i.item_quantity"],
      "Workers Planned": 2,
      "Workers Launched": 2,
      "Single Copy": false,
      "Shared Hit Blocks": 13440,
      "Shared Read Blocks": 0,
      "Plans": [
        {
          "Node Type": "Hash Join",
          "Parent Relationship": "Outer",
          "Parallel Aware": false,
          "Async Capable": false,
          "Join Type": "Inner",
          "Startup Cost": 2992.04,
          "Total Cost": 18562.50,
          "Plan Rows": 12,
          "Plan Width": 52,
          "Actual Startup Time": 194.967,
          "Actual Total Time": 365.814,
          "Workers": [
            {
              "Worker Number": 1,
              "Actual Startup Time": 153.694,
              "Actual Total Time": 327.655,
              "Actual Rows": 3,
              "Actual Loops": 1,
              "Shared Hit Blocks": 4444,
            }
          ],
          "Plans": [
            {
              "Node Type": "Seq Scan",
              "Parent Relationship": "Outer",
              "Parallel Aware": true,
              "Async Capable": false,
              "Relation Name": "order_items",
              "Schema": "public",
              "Alias": "i",
              "Startup Cost": 0.00,
              "Total Cost": 14476.67,
              "Plan Rows": 416667,
              "Plan Width": 36,
              "Actual Startup Time": 0.179,
              "Actual Total Time": 86.743,
              "Actual Rows": 333333,
              "Actual Loops": 3,
              "Output": ["i.item_id", "i.order_id", "i.product_id", "i.product_name", "i.item_price", "i.item_quantity", "i.item_amount"],
              "Shared Hit Blocks": 10310,
              "Workers": [
                {
                  "Worker Number": 0,
                  "Actual Startup Time": 0.217,
                  "Actual Total Time": 94.517,
                  "Actual Rows": 314862,
                  "Actual Loops": 1,
                  "Shared Hit Blocks": 3246,
                  "Shared Read Blocks": 0,
                  "Shared Dirtied Blocks": 0,
                  "Shared Written Blocks": 0,
                  "Local Hit Blocks": 0,
                  "Local Read Blocks": 0,
                  "Local Dirtied Blocks": 0,
                  "Local Written Blocks": 0,
                  "Temp Read Blocks": 0,
                  "Temp Written Blocks": 0
                },
                {
                  "Worker Number": 1,
                  "Actual Startup Time": 0.174,
                  "Actual Total Time": 83.620,
                  "Actual Rows": 327375,
                  "Actual Loops": 1,
                  "Shared Hit Blocks": 3375
                }
              ]
            },
            {
              "Node Type": "Hash",
              "Parent Relationship": "Inner",
              "Parallel Aware": false,
              "Async Capable": false,
              "Startup Cost": 2992.00,
              "Total Cost": 2992.00,
              "Plan Rows": 3,
              "Plan Width": 24,
              "Actual Startup Time": 83.128,
              "Actual Total Time": 83.128,
              "Actual Rows": 1,
              "Actual Loops": 3,
              "Output": ["o.order_id", "o.user_id", "o.order_status", "o.order_amount"],
              "Hash Buckets": 1024,
              "Workers": [
                {
                  "Worker Number": 1,
                  "Actual Startup Time": 44.367,
                  "Actual Total Time": 44.368,
                  "Actual Rows": 1,
                  "Actual Loops": 1,
                  "Shared Hit Blocks": 992
                }
              ],
              "Plans": [
                {
                  "Node Type": "Seq Scan",
                  "Parent Relationship": "Outer",
                  "Parallel Aware": false,
                  "Async Capable": false,
                  "Relation Name": "orders",
                  "Schema": "public",
                  "Alias": "o",
                  "Startup Cost": 0.00,
                  "Total Cost": 2992.00,
                  "Plan Rows": 3,
                  "Plan Width": 24,
                  "Actual Startup Time": 41.898,
                  "Actual Total Time": 83.110,
                  "Actual Rows": 1,
                  "Actual Loops": 3,
                  "Output": ["o.order_id", "o.user_id", "o.order_status", "o.order_amount"],
                  "Filter": "((o.user_id = 8888) AND (o.create_time >= (now() - '3 mons'::interval)))",
                  "Rows Removed by Filter": 99999,
                  "Shared Hit Blocks": 2976,
                  "Temp Written Blocks": 0,
                  "Workers": [
                    {
                      "Worker Number": 1,
                      "Actual Startup Time": 10.948,
                      "Actual Total Time": 44.354,
                      "Actual Rows": 1,
                      "Actual Loops": 1,
                      "Shared Hit Blocks": 992,
                    }
                  ]
                }
              ]
            }
          ]
        }
      ]
    },
    "Planning": {
      "Shared Hit Blocks": 6,
      "Shared Read Blocks": 0,
      "Shared Dirtied Blocks": 0,
      "Shared Written Blocks": 0,
      "Local Hit Blocks": 0,
      "Local Read Blocks": 0,
      "Local Dirtied Blocks": 0,
      "Local Written Blocks": 0,
      "Temp Read Blocks": 0,
      "Temp Written Blocks": 0
    },
    "Planning Time": 3.351,
    "Triggers": [
    ],
    "Execution Time": 460.523
  }
]
```

打开 👉 **[explain.datadoghq.com](https://explain.datadoghq.com/)** 把生成的 JSON 完整粘贴进去。


贴入后会生成如下图片


![](https://files.mdnice.com/user/12036/29579c6e-0e41-4765-ab13-d2a7071c0eb0.png)

- 图片可以清晰看到数据流向，谁是父节点，谁是子节点
- 图片中颜色越深代表耗时越久

非常清晰

## 自支持数据库

目前支持4种数据库
- PostgreSQL
- MySQL
- SQL Server
- MongoDB

## 总结

下次我们想要自己分析慢SQL，可以使用这个工具试试

使用也很简单

```sql
EXPLAIN (ANALYZE, FORMAT JSON, VERBOSE, BUFFERS) 
```

不过现在AI时代，大部分情况可能直接丢给AI，让AI给优化建议

但是AI的文字总体来说肯定是不如这个图表直观

🔗 **神器地址**：[https://explain.datadoghq.com/](https://explain.datadoghq.com/)
# 青桥公益讲堂即时字幕服务

编辑校样并选定开场词表，人工速记台送入分词讲稿，值班员逐卡领播。组织者可在收场后按卷号核对观众实际看到的文字及其原分块出处。

## 运行

使用 Python 3.11 标准库。从项目根目录执行：

```sh
python3 -B -m lecture.http_api --db ./lecture.sqlite3 --port 8765
python3 -B check_project.py
python3 -B -m tests.test_runtime
```

第一条命令在 `127.0.0.1` 启动服务。默认屏号为 `main`，新库可以用 `--screen` 配置一个固定屏号。同库重开保留场次、草稿、实显和原卷，重新启动时使用同一屏号。第二条命令的入口由运行环境提供，执行完整回归。在仅有仓库源码的独立目录，也可用 `python3 -B -m unittest discover` 执行套件。第三条命令从 `examples/lecture.json` 加载样例，在独立临时库启动环回服务并验证实际结果，使用完后清理临时目录。回归和样例无需先手工启动服务。

## JSON HTTP

下列路由均使用 POST，请求体为 UTF-8 JSON 对象。成功返回 HTTP 200。业务错误返回 `{"error":{"code":"…","message":"…"}}`。400 表示输入不合法，404 表示找不到指定资源，409 表示身份、序号或业务状态冲突。参数必须与路由所列字段相符。

| 路由 | 请求字段 | 成功结果 |
| --- | --- | --- |
| `/register` | `lecture_id`, `title` | 场次对象，含 `status`、`frozen_id`、`archive_id`。同号同标题返回原场次，异标题冲突。 |
| `/draft` | `lecture_id`, `terms` | 带 `draft_id` 的草稿。`terms` 是 `{"words":["东","岸"],"text":"河边"}` 这类词条的数组。 |
| `/preview` | `draft_id`, `words` | `cards` 按试读顺序列 `text`、`first_word`、`last_word`。 |
| `/open` | `lecture_id`, `draft_id` | 带 `frozen_id` 的开场场次。开场期间同一草稿重发可取原开场结果。 |
| `/append` | `lecture_id`, `chunk_no`, `words` | 已接纳的场次、块号及首末原词号。 |
| `/end` | `lecture_id` | `final_word` 和场次号，空场末词为 0。开场期间重发得到同一结果。 |
| `/next` | `lecture_id`, `screen_id`, `request_id` | `status` 为 `displayed`、`waiting` 或 `done`，仅 `displayed` 附上非空 `receipt`。 |
| `/receipt` | `request_id` | `receipt` 为原实显首执，尚无实显时为 `null`。 |
| `/view` | `lecture_id`, `screen_id` | `sequence`、`next_word` 和当前 `card`。空屏为序号 0、下一词 1 和 `null` 卡。 |
| `/close` | `lecture_id` | 状态为 `closed` 的场次及其固定 `archive_id`。同场重取返回原卷号。 |
| `/archive` | `archive_id` | 卷号、场次、屏号、末词号和按实际实显序排列的 `cards`，每张卡附上按原词号排序的 `origins`。 |

`lecture_id`、`title`、`screen_id` 和 `request_id` 使用非空字符串。块号、草稿号和卷号为正整数。原词及替读文字使用非空字符串，按字面比较并保留大小写和空白。空词表表示原样播读。空试读合法，转写分块必须非空。试读可以查询旧草稿，开场后拒绝提交新草稿。分块只接受本场下一块，未开场或末尾后拒绝追加。

试读从左到右选同起点最长的完整词条，没有匹配就输出一个原词。直播在同一读取截面判定可播性。开放输入的剩余词仍可接成长词条时，当前起点待词，已经确定的前卡照常播发。真实末尾或不相符的续词能解开候选。原词闭区间从 1 开始，可跨块。`origins` 记录各相交块的 `chunk_no`、`first_in_chunk`、`last_in_chunk`、`first_word`、`last_word` 和 `words`，块内位置也从 1 开始。

首执包括请求号、场次、屏、实显序号、卡文及实际覆盖。实显提交后原号绑定本次参数，同号同参复领取原首执，异参返回 `request_conflict`。待词和播完不分配实显序号，也不绑定请求号。出画前没有下一张确定卡时可按原号再领。已收场可以读当前屏和复领原首执，新号领播返回 `done`。收场须先收到真实末尾并播完整场，核对不通过时不封卷。

## 样例剧本

以替读表「东／岸 → 河边」和「东／岸／站 → 总站」开场。第一块「请／东／岸」只能先亮「请」。第二块「站」到达后，下一张是覆盖词 2–4 的「总站」。出画后丢弃首执响应，重开并以原号复领时仍得到同一张卡。收场卷里「总站」只有一条，来源包括第 1 块第 2–3 词和第 2 块第 1 词。完整回归还走相同前段直接结束的分支，此时出画「河边」覆盖词 2–3。

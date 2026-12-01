# 青榆社区合唱排练谱

指挥登记分拍唱词和反复段。领唱拆合谱卡、插拍、选择提示并校样。排练员按正式谱次领票并报唱，带班人凭实唱回执和原票结课。

## 运行

需要 Python 3.11，使用标准库。命令从项目根目录运行。

```sh
python3 -B check_project.py
python3 -B -m reading.service demo
python3 -B -m reading.service serve --database rehearsal.sqlite3 --port 8765
```

第一条使用平台提供的完整回归入口，在测试临时目录运行数据库和环回服务。demo 使用独立临时库，从样例发行领原票，合卡插拍再发行，重开后报唱并打印实测结果。服务只绑定 `127.0.0.1`，用相同数据库路径重开会保留业务记录。

## JSON API

对以下路径发送 UTF-8 JSON 对象，使用 HTTP POST。成功返回 HTTP 200 和 JSON。业务拒绝返回 HTTP 400 与 `{"error":"错误码"}`，未知路径返回 404。谱号 `S1`、草稿号 `R1`、正式发行号 `E1`、领读票号 `T1`、结课件号 `C1` 分属不同标识空间。示例中的号码应以实际返回为准。

| 路径 | 请求对象 | 结果 |
| --- | --- | --- |
| `/edit` | `{"action":"register","beats":[{"source":10,"lyric":"A"},{"source":20,"lyric":"B"}],"repeats":[{"start":20,"end":20,"passes":2}]}` | 保存原谱并返回根草稿、卡布局及展开唱序。`repeats` 可省略。 |
| `/edit` | `{"action":"split","revision":"R1","card":1,"after":10}` | 在所给卡内的来源拍之后拆卡，返回子草稿及重校样。 |
| `/edit` | `{"action":"merge","revision":"R2","card":1}` | 合并指定卡及其右邻，返回子草稿及重校样。 |
| `/edit` | `{"action":"insert","revision":"R2","after":10,"beat":{"source":50,"lyric":"D"}}` | 在指定来源拍和下一拍之间插拍。新拍归入前拍所在卡。 |
| `/edit` | `{"action":"read","revision":"R1"}` 或 `{"action":"original","score":"S1"}` | 读回草稿及当前校样，或读回原谱登记。 |
| `/mark` | `{"action":"mark","revision":"R2","start":2,"end":2,"text":"换气"}` | 在该草稿唱序上标注闭区间，返回更新后的校样。`start` 和 `end` 是演唱拍标识。 |
| `/mark` | `{"action":"proof","revision":"R2"}` | 返回各提示在该草稿上的有序连续片段。 |
| `/issue_edition` | `{"action":"issue","revision":"R2"}`、`{"action":"read","release":"E1"}` 或 `{"action":"current"}` | 发行、按号读取正式正本或读取当前正式正本。 |
| `/read_ticket` | `{"session":"周三晚排","release":"E1"}` 或 `{"ticket":"T1"}` | 领票或原样复领。每拍包括 `beat`、`source`、`pass_no`、`lyric`、`card` 和 `cues`。 |
| `/report` | `{"session":"周三晚排","ticket":"T1","beat":2}` | 接受实唱并返回回执。相同票拍重报返回原回执。 |
| `/close` | `{"session":"周三晚排"}` 或 `{"closing":"C1"}` | 按实唱接收顺序封件或读回固定件。 |
| `/samples` | `{}` | 初始化并返回样例发行。已有当前发行时保留指针，重复初始化返回原样例。 |

可先用样例取得正式版和演唱拍标识，再按返回的版本领票。

```sh
curl -fsS -H 'Content-Type: application/json' -d '{}' http://127.0.0.1:8765/samples
curl -fsS -H 'Content-Type: application/json' -d '{"session":"周三晚排","release":"E1"}' http://127.0.0.1:8765/read_ticket
```

来源拍号可以不随唱序递增。反复段用原谱顺序判断，包含首尾，每段至少两遍，不可重叠。卡号从 1 起，按当前草稿的布局确定。拆卡后两张卡都须有拍。新拍的来源号须在指定草稿内唯一，插入反复段内部时随段重唱。空提示用 `"text":""` 表示，无提示拍的 `cues` 为 `[]`。例如先选第一遍 B、C，再在这两拍之间插入 D，校样会分成两段，D 和第二遍照常领读且无此提示。

标注及后续编辑保留既有正式正本。发行正本的 `cues` 按提交顺序列出有效演唱拍；领读票固定实际交付的各拍及提示。回报以票为准，允许报唱无提示拍。错场、未知票或票外拍拒收。结课仅收入有效实唱，已登记且零实唱的场次可封空件。后续报唱可以再封新件，原件仍按原号读回。
